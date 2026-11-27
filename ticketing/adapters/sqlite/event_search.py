"""活动搜索与详情只读投影：单条 SQL，不加载领域聚合。"""

from __future__ import annotations

import sqlite3
from decimal import Decimal

from ticketing.catalog.policies import SortPlan
from ticketing.shared.dto import (
    EventCardView,
    EventDetailView,
    EventSearchCriteria,
    Page,
    SessionDetailView,
    TicketTypeView,
)
from ticketing.shared.timeutil import from_iso, to_iso
from ticketing.shared.types import EventId, EventSessionId, TicketTypeId

_ORDER_COLUMNS = {
    "start_at": "e.start_at",
    "price": "CAST(e.min_price AS REAL)",
    "published_at": "e.published_at",
}
_BASE_FROM = "FROM event e JOIN app_user u ON u.id = e.organizer_id"
_BASE_WHERE = (
    "e.status IN ('published', 'ended') "
    "AND e.visibility = 'listed' "
    "AND e.start_at IS NOT NULL"
)


class SqliteEventSearchReadPort:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def search(self, criteria: EventSearchCriteria) -> Page[EventCardView]:
        clauses = [_BASE_WHERE]
        params: list[object] = []
        if criteria.location:
            clauses.append("e.location LIKE ?")
            params.append(f"%{criteria.location}%")
        if criteria.start_from is not None:
            clauses.append("e.start_at >= ?")
            params.append(to_iso(criteria.start_from))
        if criteria.start_to is not None:
            clauses.append("e.start_at <= ?")
            params.append(to_iso(criteria.start_to))
        if criteria.organizer:
            clauses.append("u.display_name LIKE ?")
            params.append(f"%{criteria.organizer}%")
        if criteria.min_price is not None:
            clauses.append("CAST(e.min_price AS REAL) >= ?")
            params.append(float(criteria.min_price))
        if criteria.max_price is not None:
            clauses.append("CAST(e.min_price AS REAL) <= ?")
            params.append(float(criteria.max_price))
        if criteria.keyword:
            clauses.append("(e.title LIKE ? OR u.display_name LIKE ?)")
            params.extend([f"%{criteria.keyword}%"] * 2)

        where = " AND ".join(clauses)
        total = self._conn.execute(
            f"SELECT COUNT(*) {_BASE_FROM} WHERE {where}", params
        ).fetchone()[0]

        sorts = SortPlan().normalize(
            [(spec.field, spec.descending) for spec in criteria.sorts]
        )
        if sorts:
            order = ", ".join(
                f"{_ORDER_COLUMNS[spec.field]} {'DESC' if spec.descending else 'ASC'}"
                for spec in sorts
            )
        else:
            order = "e.start_at ASC, e.published_at ASC, e.id ASC"

        page = max(criteria.page.page, 1)
        size = max(criteria.page.size, 1)
        rows = self._conn.execute(
            f"""
            SELECT e.id, e.title, e.location, e.start_at, e.min_price,
                   u.display_name AS organizer_name,
                   COALESCE((
                     SELECT SUM(s.capacity - s.booked_count)
                       FROM event_session s WHERE s.event_id = e.id
                   ), 0) AS remaining
              {_BASE_FROM}
             WHERE {where}
             ORDER BY {order}
             LIMIT ? OFFSET ?
            """,
            [*params, size, (page - 1) * size],
        ).fetchall()

        return Page(
            items=[
                EventCardView(
                    event_id=EventId(row["id"]),
                    title=row["title"],
                    location=row["location"],
                    start_at=from_iso(row["start_at"]),
                    min_price=(
                        Decimal(row["min_price"])
                        if row["min_price"] is not None
                        else Decimal("0")
                    ),
                    remaining=row["remaining"],
                    organizer_name=row["organizer_name"],
                )
                for row in rows
            ],
            total=total,
            page=page,
            size=size,
        )

    def get_detail(
        self, event_id: EventId, viewer=None
    ) -> EventDetailView | None:
        row = self._conn.execute(
            f"""
            SELECT e.*, u.display_name AS organizer_name
              {_BASE_FROM}
             WHERE e.id = ?
            """,
            (str(event_id),),
        ).fetchone()
        if row is None:
            return None

        sessions = [
            self._session_view(session_row)
            for session_row in self._conn.execute(
                "SELECT * FROM event_session WHERE event_id = ? ORDER BY start_at",
                (str(event_id),),
            ).fetchall()
        ]
        return EventDetailView(
            event_id=EventId(row["id"]),
            title=row["title"],
            category=row["category"],
            location=row["location"],
            description=row["description"],
            cover_url=row["cover_url"],
            start_at=from_iso(row["start_at"]) if row["start_at"] else None,
            end_at=from_iso(row["end_at"]) if row["end_at"] else None,
            sale_start_at=from_iso(row["sale_start_at"]),
            registration_deadline=from_iso(row["registration_deadline"]),
            organizer_name=row["organizer_name"],
            average_rating=self._average_rating(event_id),
            sessions=sessions,
        )

    def _session_view(self, row: sqlite3.Row) -> SessionDetailView:
        tickets = self._conn.execute(
            "SELECT * FROM ticket_type WHERE session_id = ? ORDER BY price, id",
            (row["id"],),
        ).fetchall()
        return SessionDetailView(
            session_id=EventSessionId(row["id"]),
            start_at=from_iso(row["start_at"]),
            end_at=from_iso(row["end_at"]),
            location=row["location"],
            capacity=row["capacity"],
            booked=row["booked_count"],
            remaining=row["capacity"] - row["booked_count"],
            ticket_types=[
                TicketTypeView(
                    ticket_type_id=TicketTypeId(ticket["id"]),
                    name=ticket["name"],
                    price=Decimal(ticket["price"]),
                    quota=ticket["quota"],
                    sold=ticket["sold_count"],
                    remaining=ticket["quota"] - ticket["sold_count"],
                )
                for ticket in tickets
            ],
        )

    def _average_rating(self, event_id: EventId) -> Decimal:
        table = self._conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'evaluation'"
        ).fetchone()
        if table is None:
            return Decimal("0")
        value = self._conn.execute(
            "SELECT AVG(rating) FROM evaluation WHERE event_id = ?",
            (str(event_id),),
        ).fetchone()[0]
        return Decimal(str(value)).quantize(Decimal("0.01")) if value else Decimal("0")
