"""REQ-020：10 轮 × 10 并发抢最后 1 个名额，可用性 ≥ 99%。

运行：python -m tests.perf.concurrency_benchmark
"""

from __future__ import annotations

import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from ticketing.adapters.sqlite.access_repo import SqliteAccessRepository
from ticketing.adapters.sqlite.audit_repo import SqliteAuditRepository
from ticketing.adapters.sqlite.db import Database, SqliteUnitOfWork
from ticketing.adapters.sqlite.event_repo import (
    SqliteEventRepository,
    SqliteEventSessionRepository,
)
from ticketing.adapters.sqlite.idempotency_store import SqliteIdempotencyStore
from ticketing.adapters.sqlite.registration_repo import SqliteRegistrationRepository
from ticketing.adapters.sqlite.seat_inventory import SqliteSeatInventory
from ticketing.adapters.sqlite.user_repo import SqliteUserRepository
from ticketing.audit.service import AuditService
from ticketing.catalog.domain import Event, EventSession, TicketType
from ticketing.identity.domain import User
from ticketing.registration.dto import RegisterCommand, RegistrationOutcomeStatus
from ticketing.registration.services import RegistrationService
from ticketing.shared.context import ActorContext
from ticketing.shared.types import (
    EventId,
    EventSessionId,
    EventStatus,
    Role,
    TicketTypeId,
    UserId,
    Visibility,
)

ROUNDS = 10
CONCURRENCY = 10
NOW = datetime.now(timezone.utc).replace(microsecond=0)


class _Outbox:
    def enqueue(self, event) -> None:
        pass

    def fetch_pending(self, limit, now):
        return []

    def mark_published(self, outbox_id, now) -> None:
        pass

    def mark_failed(self, outbox_id, error, next_at) -> None:
        pass


def _user(user_id: str, account: str, roles: set[Role]) -> User:
    return User(
        id=UserId(user_id),
        account=account,
        display_name=account,
        password_hash="x",
        phone="",
        roles=roles,
        is_active=True,
        failed_login_count=0,
        locked_until=None,
        created_at=NOW,
        version=0,
    )


def _seed_users(db: Database) -> None:
    with SqliteUnitOfWork(db) as uow:
        users = SqliteUserRepository(uow.conn)
        users.add_user(_user("org", "org", {Role.ORGANIZER}))
        for index in range(CONCURRENCY):
            users.add_user(
                _user(f"p{index}", f"p{index}", {Role.PARTICIPANT})
            )


def _seed_round(db: Database, index: int) -> tuple[EventId, EventSessionId, TicketTypeId]:
    event_id = EventId(f"e{index}")
    session_id = EventSessionId(f"s{index}")
    ticket_id = TicketTypeId(f"t{index}")
    with SqliteUnitOfWork(db) as uow:
        SqliteEventRepository(uow.conn).add(
            Event(
                id=event_id,
                organizer_id=UserId("org"),
                title=f"并发场次 {index}",
                category="音乐",
                location="中心广场",
                description="",
                cover_url=None,
                start_at=NOW + timedelta(hours=2),
                end_at=NOW + timedelta(hours=4),
                sale_start_at=NOW - timedelta(hours=1),
                registration_deadline=NOW + timedelta(hours=1),
                status=EventStatus.PUBLISHED,
                visibility=Visibility.LISTED,
                delisting_reason=None,
                review_note=None,
                reviewed_by=None,
                reviewed_at=None,
                min_price=Decimal("10.00"),
                published_at=NOW,
                created_at=NOW,
                updated_at=NOW,
                revision=1,
                version=0,
            )
        )
        SqliteEventSessionRepository(uow.conn).add(
            EventSession(
                id=session_id,
                event_id=event_id,
                start_at=NOW + timedelta(hours=2),
                end_at=NOW + timedelta(hours=4),
                location="中心广场",
                capacity=1,
                booked_count=0,
                next_waitlist_no=0,
                settled_at=None,
                ticket_types=[
                    TicketType(
                        id=ticket_id,
                        session_id=session_id,
                        name="普通票",
                        price=Decimal("10.00"),
                        quota=1,
                        sold_count=0,
                    )
                ],
                version=0,
            )
        )
    return event_id, session_id, ticket_id


def _service(conn) -> RegistrationService:
    return RegistrationService(
        events=SqliteEventRepository(conn),
        sessions=SqliteEventSessionRepository(conn),
        registrations=SqliteRegistrationRepository(conn),
        seats=SqliteSeatInventory(conn),
        idempotency=SqliteIdempotencyStore(conn),
        access=SqliteAccessRepository(conn),
        users=SqliteUserRepository(conn),
        outbox=_Outbox(),
        audit=AuditService(SqliteAuditRepository(conn)),
    )


def run_round(db: Database, index: int) -> tuple[bool, str, float]:
    event_id, session_id, ticket_id = _seed_round(db, index)
    barrier = threading.Barrier(CONCURRENCY)
    outcomes: list = []
    errors: list = []
    durations: list[float] = []
    lock = threading.Lock()

    def worker(slot: int) -> None:
        try:
            barrier.wait(timeout=10)
            started = time.perf_counter()
            with SqliteUnitOfWork(db) as uow:
                result = _service(uow.conn).register(
                    RegisterCommand(
                        event_id=event_id,
                        session_id=session_id,
                        ticket_type_id=ticket_id,
                        beneficiaries=(UserId(f"p{slot}"),),
                        request_id=f"race-{index}-{slot}",
                        now=NOW,
                    ),
                    ActorContext(
                        user_id=UserId(f"p{slot}"),
                        roles=frozenset({Role.PARTICIPANT}),
                    ),
                )
                with lock:
                    outcomes.extend(result.outcomes)
            with lock:
                durations.append(time.perf_counter() - started)
        except Exception as exc:  # pragma: no cover - 失败即记录
            with lock:
                errors.append(f"slot {slot}: {exc}")

    threads = [
        threading.Thread(target=worker, args=(slot,))
        for slot in range(CONCURRENCY)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
        if thread.is_alive():
            errors.append("thread timeout")

    registered = [
        item
        for item in outcomes
        if item.status is RegistrationOutcomeStatus.REGISTERED
    ]
    waitlisted = [
        item
        for item in outcomes
        if item.status is RegistrationOutcomeStatus.WAITLISTED
    ]

    with SqliteUnitOfWork(db) as uow:
        snapshot = SqliteSeatInventory(uow.conn).snapshot(session_id)
        records = SqliteRegistrationRepository(uow.conn).list_by_session(
            session_id
        )

    ok = (
        not errors
        and len(registered) == 1
        and len(waitlisted) == CONCURRENCY - 1
        and snapshot.booked == 1
        and len(records) == CONCURRENCY
    )
    detail = (
        f"round {index:02d}: registered={len(registered)} "
        f"waitlisted={len(waitlisted)} booked={snapshot.booked} "
        f"errors={len(errors)} max={max(durations) * 1000 if durations else 0:.1f}ms"
    )
    return ok, detail, max(durations) if durations else 0.0


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(Path(tmp) / "race.db")
        db.initialize()
        _seed_users(db)
        total = ROUNDS * CONCURRENCY
        failures = 0
        max_duration = 0.0
        for index in range(ROUNDS):
            ok, detail, duration = run_round(db, index)
            print(detail, "OK" if ok else "FAIL")
            if not ok:
                failures += CONCURRENCY
            max_duration = max(max_duration, duration)

    availability = (total - failures) / total * 100
    print(
        f"requests: {total}; failures: {failures}; "
        f"availability: {availability:.2f}%; max transaction: {max_duration * 1000:.1f}ms"
    )
    ok = availability >= 99.0 and failures == 0
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
