import tempfile
import threading
import unittest
from datetime import timedelta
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
from ticketing.registration.dto import (
    RegisterCommand,
    RegistrationOutcomeStatus,
)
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

from tests.support import NOW, RecordingOutbox

PARTICIPANTS = 10
CAPACITY = 1


class ConcurrencyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Database(Path(self.tmp.name) / "race.db")
        self.db.initialize()
        self.event_id = EventId("e1")
        self.session_id = EventSessionId("s1")
        self.ticket_id = TicketTypeId("t1")
        self.participant_ids = [UserId(f"p{index}") for index in range(PARTICIPANTS)]
        self._seed()

    def _seed(self) -> None:
        with SqliteUnitOfWork(self.db) as uow:
            users = SqliteUserRepository(uow.conn)
            for role, account in ((Role.ORGANIZER, "org"), (Role.ADMIN, "admin")):
                users.add_user(self._user(UserId(account), account, {role}))
            for index, user_id in enumerate(self.participant_ids):
                users.add_user(
                    self._user(user_id, f"p{index}", {Role.PARTICIPANT})
                )

            events = SqliteEventRepository(uow.conn)
            sessions = SqliteEventSessionRepository(uow.conn)
            events.add(
                Event(
                    id=self.event_id,
                    organizer_id=UserId("org"),
                    title="抢票现场",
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
                    reviewed_by=UserId("admin"),
                    reviewed_at=NOW,
                    min_price=Decimal("10.00"),
                    published_at=NOW,
                    created_at=NOW,
                    updated_at=NOW,
                    revision=1,
                    version=0,
                )
            )
            sessions.add(
                EventSession(
                    id=self.session_id,
                    event_id=self.event_id,
                    start_at=NOW + timedelta(hours=2),
                    end_at=NOW + timedelta(hours=4),
                    location="中心广场",
                    capacity=CAPACITY,
                    booked_count=0,
                    next_waitlist_no=0,
                    settled_at=None,
                    ticket_types=[
                        TicketType(
                            id=self.ticket_id,
                            session_id=self.session_id,
                            name="普通票",
                            price=Decimal("10.00"),
                            quota=CAPACITY,
                            sold_count=0,
                        )
                    ],
                    version=0,
                )
            )

    @staticmethod
    def _user(user_id: UserId, account: str, roles: set[Role]) -> User:
        return User(
            id=user_id,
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

    def _service(self, conn) -> RegistrationService:
        return RegistrationService(
            events=SqliteEventRepository(conn),
            sessions=SqliteEventSessionRepository(conn),
            registrations=SqliteRegistrationRepository(conn),
            seats=SqliteSeatInventory(conn),
            idempotency=SqliteIdempotencyStore(conn),
            access=SqliteAccessRepository(conn),
            users=SqliteUserRepository(conn),
            outbox=RecordingOutbox(),
            audit=AuditService(SqliteAuditRepository(conn)),
        )

    def test_ten_concurrent_requests_claim_exactly_one_seat(self) -> None:
        barrier = threading.Barrier(PARTICIPANTS)
        outcomes = []
        errors = []

        def worker(index: int) -> None:
            try:
                barrier.wait()
                with SqliteUnitOfWork(self.db) as uow:
                    result = self._service(uow.conn).register(
                        RegisterCommand(
                            event_id=self.event_id,
                            session_id=self.session_id,
                            ticket_type_id=self.ticket_id,
                            beneficiaries=(self.participant_ids[index],),
                            request_id=f"race-{index}",
                            now=NOW,
                        ),
                        ActorContext(
                            user_id=self.participant_ids[index],
                            roles=frozenset({Role.PARTICIPANT}),
                        ),
                    )
                    outcomes.extend(result.outcomes)
            except Exception as exc:  # pragma: no cover - 失败时保留现场
                errors.append(exc)

        threads = [
            threading.Thread(target=worker, args=(index,))
            for index in range(PARTICIPANTS)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
            self.assertFalse(thread.is_alive())

        self.assertEqual(errors, [])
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
        self.assertEqual(len(registered), 1)
        self.assertEqual(len(waitlisted), PARTICIPANTS - 1)
        self.assertEqual(
            sorted(item.waitlist_no for item in waitlisted),
            list(range(1, PARTICIPANTS)),
        )

        with SqliteUnitOfWork(self.db) as uow:
            snapshot = SqliteSeatInventory(uow.conn).snapshot(self.session_id)
            records = SqliteRegistrationRepository(uow.conn).list_by_session(
                self.session_id
            )
        self.assertEqual(snapshot.booked, CAPACITY)
        self.assertEqual(len(records), PARTICIPANTS)
        self.assertLessEqual(snapshot.booked, snapshot.capacity)


if __name__ == "__main__":
    unittest.main()
