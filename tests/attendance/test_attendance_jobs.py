import tempfile
import unittest
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from ticketing.adapters.sqlite.db import Database, SqliteUnitOfWork
from ticketing.adapters.sqlite.event_repo import (
    SqliteEventRepository,
    SqliteEventSessionRepository,
)
from ticketing.adapters.sqlite.operations_read import SqliteOperationsReadPort
from ticketing.adapters.sqlite.registration_repo import SqliteRegistrationRepository
from ticketing.adapters.sqlite.audit_repo import SqliteAuditRepository
from ticketing.attendance.services import AttendanceJobService
from ticketing.audit.service import AuditService
from ticketing.catalog.domain import Event, EventSession, TicketType
from ticketing.identity.domain import User
from ticketing.registration.domain import Registration
from ticketing.shared.types import (
    CheckInMethod,
    EventId,
    EventSessionId,
    EventStatus,
    PaymentStatus,
    RegistrationId,
    RegistrationStatus,
    Role,
    TicketTypeId,
    UserId,
    Visibility,
)

from tests.support import NOW

EVENT = EventId("e1")
SESSION = EventSessionId("s1")
TICKET = TicketTypeId("t1")


class _Scope:
    def __init__(self, db: Database) -> None:
        self._uow = SqliteUnitOfWork(db)

    def __enter__(self):
        self._uow.__enter__()
        conn = self._uow.conn
        self.registrations = SqliteRegistrationRepository(conn)
        self.sessions = SqliteEventSessionRepository(conn)
        self.events = SqliteEventRepository(conn)
        self.audit = AuditService(SqliteAuditRepository(conn))
        return self

    def __exit__(self, exc_type, exc, tb):
        return self._uow.__exit__(exc_type, exc, tb)


class AttendanceJobServiceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Database(Path(self.tmp.name) / "jobs.db")
        self.db.initialize()
        self._seed()

    def _user(self, user_id: str, roles: set[Role]) -> User:
        return User(
            id=UserId(user_id),
            account=user_id,
            display_name=user_id,
            password_hash="x",
            phone="",
            roles=roles,
            is_active=True,
            failed_login_count=0,
            locked_until=None,
            created_at=NOW,
            version=0,
        )

    def _seed(self) -> None:
        with SqliteUnitOfWork(self.db) as uow:
            from ticketing.adapters.sqlite.user_repo import SqliteUserRepository

            users = SqliteUserRepository(uow.conn)
            for account, roles in (
                ("org", {Role.ORGANIZER}),
                ("admin", {Role.ADMIN}),
                ("inspector", {Role.INSPECTOR}),
                ("alice", {Role.PARTICIPANT}),
                ("bob", {Role.PARTICIPANT}),
                ("carol", {Role.PARTICIPANT}),
            ):
                users.add_user(self._user(account, roles))

            events = SqliteEventRepository(uow.conn)
            sessions = SqliteEventSessionRepository(uow.conn)
            events.add(
                Event(
                    id=EVENT,
                    organizer_id=UserId("org"),
                    title="已结束活动",
                    category="音乐",
                    location="中心广场",
                    description="",
                    cover_url=None,
                    start_at=NOW - timedelta(hours=2),
                    end_at=NOW - timedelta(hours=1),
                    sale_start_at=NOW - timedelta(days=1),
                    registration_deadline=NOW - timedelta(hours=3),
                    status=EventStatus.PUBLISHED,
                    visibility=Visibility.LISTED,
                    delisting_reason=None,
                    review_note=None,
                    reviewed_by=UserId("admin"),
                    reviewed_at=NOW - timedelta(days=1),
                    min_price=Decimal("10.00"),
                    published_at=NOW - timedelta(days=1),
                    created_at=NOW - timedelta(days=2),
                    updated_at=NOW - timedelta(days=2),
                    revision=1,
                    version=0,
                )
            )
            sessions.add(
                EventSession(
                    id=SESSION,
                    event_id=EVENT,
                    start_at=NOW - timedelta(hours=2),
                    end_at=NOW - timedelta(hours=1),
                    location="中心广场",
                    capacity=3,
                    booked_count=2,
                    next_waitlist_no=1,
                    settled_at=None,
                    ticket_types=[
                        TicketType(
                            id=TICKET,
                            session_id=SESSION,
                            name="普通票",
                            price=Decimal("10.00"),
                            quota=3,
                            sold_count=2,
                        )
                    ],
                    version=0,
                )
            )

            registrations = SqliteRegistrationRepository(uow.conn)
            registrations.add(
                Registration.create_confirmed(
                    id=RegistrationId("r-alice"),
                    event_id=EVENT,
                    session_id=SESSION,
                    ticket_type_id=TICKET,
                    participant_id=UserId("alice"),
                    purchaser_id=UserId("alice"),
                    seat_no=1,
                    qr_nonce="n1",
                    now=NOW - timedelta(hours=4),
                )
            )
            registrations.add(
                Registration.create_confirmed(
                    id=RegistrationId("r-carol"),
                    event_id=EVENT,
                    session_id=SESSION,
                    ticket_type_id=TICKET,
                    participant_id=UserId("carol"),
                    purchaser_id=UserId("carol"),
                    seat_no=2,
                    qr_nonce="n2",
                    now=NOW - timedelta(hours=4),
                )
            )
            carol = registrations.get(RegistrationId("r-carol"))
            carol.check_in_now(UserId("inspector"), CheckInMethod.SCAN, NOW - timedelta(hours=2))
            registrations.save(carol)
            registrations.add(
                Registration.create_waitlisted(
                    id=RegistrationId("r-bob"),
                    event_id=EVENT,
                    session_id=SESSION,
                    ticket_type_id=TICKET,
                    participant_id=UserId("bob"),
                    purchaser_id=UserId("bob"),
                    waitlist_no=1,
                    qr_nonce="n3",
                    now=NOW - timedelta(hours=4),
                )
            )

        self.read_conn = self.db.connect()
        self.addCleanup(self.read_conn.close)
        self.read = SqliteOperationsReadPort(self.read_conn)
        self.job = AttendanceJobService(
            read=self.read, scope_factory=lambda: _Scope(self.db)
        )

    def _report(self):
        return self.job.settle_finished_sessions(NOW)

    def test_settle_marks_absent_and_cancels_waitlist(self) -> None:
        report = self._report()

        self.assertEqual((report.success, report.failed), (1, 0))
        with SqliteUnitOfWork(self.db) as uow:
            registrations = SqliteRegistrationRepository(uow.conn)
            alice = registrations.get(RegistrationId("r-alice"))
            bob = registrations.get(RegistrationId("r-bob"))
            carol = registrations.get(RegistrationId("r-carol"))
            session = SqliteEventSessionRepository(uow.conn).get(SESSION)

        self.assertEqual(alice.status, RegistrationStatus.ABSENT)
        self.assertEqual(bob.status, RegistrationStatus.CANCELLED)
        self.assertEqual(bob.payment_status, PaymentStatus.REFUNDED)
        self.assertEqual(carol.status, RegistrationStatus.CHECKED_IN)
        self.assertIsNotNone(session.settled_at)

    def test_settle_is_idempotent(self) -> None:
        self._report()
        second = self._report()

        self.assertEqual((second.success, second.failed), (0, 0))

    def test_close_finished_events_marks_event_ended(self) -> None:
        report = self.job.close_finished_events(NOW)

        self.assertEqual((report.success, report.failed), (1, 0))
        with SqliteUnitOfWork(self.db) as uow:
            event = SqliteEventRepository(uow.conn).get(EVENT)
        self.assertEqual(event.status, EventStatus.ENDED)


if __name__ == "__main__":
    unittest.main()
