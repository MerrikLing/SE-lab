"""活动与场次仓储。

关键约束：EventRepository.save 不写 start_at/end_at/min_price（派生字段）；
EventSessionRepository.save_metadata 不写 capacity/booked_count/next_waitlist_no/sold_count。
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from decimal import Decimal

from ticketing.catalog.domain import Event, EventSession, TicketType
from ticketing.shared.dto import Page, PageRequest
from ticketing.shared.errors import ConcurrencyConflict, ValidationError
from ticketing.shared.timeutil import from_iso, to_iso
from ticketing.shared.types import (
    EventId,
    EventSessionId,
    EventStatus,
    TicketTypeId,
    UserId,
    Visibility,
)


class SqliteEventRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get(self, event_id: EventId) -> Event | None:
        row = self._conn.execute(
            "SELECT * FROM event WHERE id = ?", (str(event_id),)
        ).fetchone()
        return _to_event(row) if row else None

    def add(self, event: Event) -> None:
        self._conn.execute(
            """
            INSERT INTO event
              (id, organizer_id, title, category, location, description, cover_url,
               start_at, end_at, sale_start_at, registration_deadline, status,
               visibility, delisting_reason, review_note, reviewed_by, reviewed_at,
               min_price, published_at, created_at, updated_at, revision, version)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(event.id),
                str(event.organizer_id),
                event.title,
                event.category,
                event.location,
                event.description,
                event.cover_url,
                _dt(event.start_at),
                _dt(event.end_at),
                to_iso(event.sale_start_at),
                to_iso(event.registration_deadline),
                event.status.value,
                event.visibility.value,
                event.delisting_reason,
                event.review_note,
                str(event.reviewed_by) if event.reviewed_by else None,
                _dt(event.reviewed_at),
                _price(event.min_price),
                _dt(event.published_at),
                to_iso(event.created_at),
                to_iso(event.updated_at),
                event.revision,
                event.version,
            ),
        )

    def save(self, event: Event) -> None:
        cursor = self._conn.execute(
            """
            UPDATE event
               SET title = ?, category = ?, location = ?, description = ?,
                   cover_url = ?, sale_start_at = ?, registration_deadline = ?,
                   status = ?, visibility = ?, delisting_reason = ?,
                   review_note = ?, reviewed_by = ?, reviewed_at = ?,
                   published_at = ?, updated_at = ?, revision = ?,
                   version = version + 1
             WHERE id = ? AND version = ?
            """,
            (
                event.title,
                event.category,
                event.location,
                event.description,
                event.cover_url,
                to_iso(event.sale_start_at),
                to_iso(event.registration_deadline),
                event.status.value,
                event.visibility.value,
                event.delisting_reason,
                event.review_note,
                str(event.reviewed_by) if event.reviewed_by else None,
                _dt(event.reviewed_at),
                _dt(event.published_at),
                to_iso(event.updated_at),
                event.revision,
                str(event.id),
                event.version,
            ),
        )
        if cursor.rowcount != 1:
            raise ConcurrencyConflict("活动数据已被其他操作修改")
        event.version += 1

    def save_derived(
        self,
        event_id: EventId,
        start_at: datetime | None,
        end_at: datetime | None,
        min_price: Decimal | None,
        now: datetime,
    ) -> None:
        self._conn.execute(
            """
            UPDATE event
               SET start_at = ?, end_at = ?, min_price = ?, updated_at = ?
             WHERE id = ?
            """,
            (_dt(start_at), _dt(end_at), _price(min_price), to_iso(now), str(event_id)),
        )

    def list_by_organizer(self, organizer_id: UserId) -> list[Event]:
        rows = self._conn.execute(
            "SELECT * FROM event WHERE organizer_id = ? ORDER BY created_at DESC",
            (str(organizer_id),),
        ).fetchall()
        return [_to_event(row) for row in rows]

    def list_by_status(
        self, status: EventStatus, page: PageRequest
    ) -> Page[Event]:
        total = self._conn.execute(
            "SELECT COUNT(*) FROM event WHERE status = ?", (status.value,)
        ).fetchone()[0]
        page_no = max(page.page, 1)
        size = max(page.size, 1)
        rows = self._conn.execute(
            """
            SELECT * FROM event WHERE status = ?
             ORDER BY updated_at, id
             LIMIT ? OFFSET ?
            """,
            (status.value, size, (page_no - 1) * size),
        ).fetchall()
        return Page(
            items=[_to_event(row) for row in rows],
            total=total,
            page=page_no,
            size=size,
        )


class SqliteEventSessionRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get(self, session_id: EventSessionId) -> EventSession | None:
        row = self._conn.execute(
            "SELECT * FROM event_session WHERE id = ?", (str(session_id),)
        ).fetchone()
        if row is None:
            return None
        return _to_session(row, self._tickets(str(session_id)))

    def list_by_event(self, event_id: EventId) -> list[EventSession]:
        rows = self._conn.execute(
            "SELECT * FROM event_session WHERE event_id = ? ORDER BY start_at",
            (str(event_id),),
        ).fetchall()
        return [_to_session(row, self._tickets(row["id"])) for row in rows]

    def add(self, session: EventSession) -> None:
        self._conn.execute(
            """
            INSERT INTO event_session
              (id, event_id, start_at, end_at, location, capacity,
               booked_count, next_waitlist_no, settled_at, version)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(session.id),
                str(session.event_id),
                to_iso(session.start_at),
                to_iso(session.end_at),
                session.location,
                session.capacity,
                session.booked_count,
                session.next_waitlist_no,
                _dt(session.settled_at),
                session.version,
            ),
        )
        for ticket in session.ticket_types:
            self._conn.execute(
                """
                INSERT INTO ticket_type (id, session_id, name, price, quota, sold_count)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    str(ticket.id),
                    str(ticket.session_id),
                    ticket.name,
                    _price(ticket.price),
                    ticket.quota,
                    ticket.sold_count,
                ),
            )

    def save_metadata(self, session: EventSession) -> None:
        self._conn.execute(
            """
            UPDATE event_session
               SET start_at = ?, end_at = ?, location = ?
             WHERE id = ?
            """,
            (
                to_iso(session.start_at),
                to_iso(session.end_at),
                session.location,
                str(session.id),
            ),
        )

        for ticket in session.ticket_types:
            self._conn.execute(
                """
                INSERT INTO ticket_type (id, session_id, name, price, quota, sold_count)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                  name = excluded.name,
                  price = excluded.price,
                  quota = excluded.quota
                """,
                (
                    str(ticket.id),
                    str(ticket.session_id),
                    ticket.name,
                    _price(ticket.price),
                    ticket.quota,
                    ticket.sold_count,
                ),
            )

    def remove(self, session_id: EventSessionId) -> None:
        try:
            self._conn.execute(
                "DELETE FROM ticket_type WHERE session_id = ?", (str(session_id),)
            )
            self._conn.execute(
                "DELETE FROM event_session WHERE id = ?", (str(session_id),)
            )
        except sqlite3.IntegrityError as exc:
            raise ValidationError("场次已有报名历史，不能删除") from exc

    def remove_ticket_type(self, ticket_type_id: TicketTypeId) -> None:
        try:
            self._conn.execute(
                "DELETE FROM ticket_type WHERE id = ?", (str(ticket_type_id),)
            )
        except sqlite3.IntegrityError as exc:
            raise ValidationError("票种已有报名历史，不能删除") from exc

    def mark_settled(self, session_id: EventSessionId, now: datetime) -> None:
        self._conn.execute(
            "UPDATE event_session SET settled_at = ? WHERE id = ? AND settled_at IS NULL",
            (to_iso(now), str(session_id)),
        )

    def count_by_event(self, event_id: EventId) -> int:
        return self._conn.execute(
            "SELECT COUNT(*) FROM event_session WHERE event_id = ?",
            (str(event_id),),
        ).fetchone()[0]

    def _tickets(self, session_id: str) -> list[TicketType]:
        rows = self._conn.execute(
            "SELECT * FROM ticket_type WHERE session_id = ? ORDER BY price, id",
            (session_id,),
        ).fetchall()
        return [_to_ticket(row) for row in rows]


def _dt(value: datetime | None) -> str | None:
    return to_iso(value) if value is not None else None


def _price(value: Decimal | None) -> str | None:
    return str(value) if value is not None else None


def _to_event(row: sqlite3.Row) -> Event:
    return Event(
        id=EventId(row["id"]),
        organizer_id=UserId(row["organizer_id"]),
        title=row["title"],
        category=row["category"],
        location=row["location"],
        description=row["description"],
        cover_url=row["cover_url"],
        start_at=from_iso(row["start_at"]) if row["start_at"] else None,
        end_at=from_iso(row["end_at"]) if row["end_at"] else None,
        sale_start_at=from_iso(row["sale_start_at"]),
        registration_deadline=from_iso(row["registration_deadline"]),
        status=EventStatus(row["status"]),
        visibility=Visibility(row["visibility"]),
        delisting_reason=row["delisting_reason"],
        review_note=row["review_note"],
        reviewed_by=UserId(row["reviewed_by"]) if row["reviewed_by"] else None,
        reviewed_at=from_iso(row["reviewed_at"]) if row["reviewed_at"] else None,
        min_price=Decimal(row["min_price"]) if row["min_price"] else None,
        published_at=from_iso(row["published_at"]) if row["published_at"] else None,
        created_at=from_iso(row["created_at"]),
        updated_at=from_iso(row["updated_at"]),
        revision=row["revision"],
        version=row["version"],
    )


def _to_session(row: sqlite3.Row, tickets: list[TicketType]) -> EventSession:
    return EventSession(
        id=EventSessionId(row["id"]),
        event_id=EventId(row["event_id"]),
        start_at=from_iso(row["start_at"]),
        end_at=from_iso(row["end_at"]),
        location=row["location"],
        capacity=row["capacity"],
        booked_count=row["booked_count"],
        next_waitlist_no=row["next_waitlist_no"],
        settled_at=from_iso(row["settled_at"]) if row["settled_at"] else None,
        ticket_types=tickets,
        version=row["version"],
    )


def _to_ticket(row: sqlite3.Row) -> TicketType:
    return TicketType(
        id=TicketTypeId(row["id"]),
        session_id=EventSessionId(row["session_id"]),
        name=row["name"],
        price=Decimal(row["price"]),
        quota=row["quota"],
        sold_count=row["sold_count"],
    )
