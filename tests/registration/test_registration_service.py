import unittest
from datetime import timedelta
from decimal import Decimal

from ticketing.adapters.sqlite.event_repo import (
    SqliteEventRepository,
    SqliteEventSessionRepository,
)
from ticketing.adapters.sqlite.idempotency_store import SqliteIdempotencyStore
from ticketing.adapters.sqlite.registration_repo import SqliteRegistrationRepository
from ticketing.adapters.sqlite.seat_inventory import SqliteSeatInventory
from ticketing.catalog.dto import CreateEventCommand, SessionDraft, TicketTypeDraft
from ticketing.catalog.services import EventAuthoringService, EventReviewService
from ticketing.identity.domain import BlacklistEntry
from ticketing.registration.dto import (
    RegisterCommand,
    RegistrationOutcomeStatus,
)
from ticketing.registration.services import RegistrationService
from ticketing.shared.errors import PermissionDenied, ValidationError
from ticketing.shared.types import RegistrationStatus, Role, UserId

from tests.support import NOW, RecordingOutbox, ServiceTestCase


class RegistrationServiceTest(ServiceTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.events = SqliteEventRepository(self.uow.conn)
        self.sessions = SqliteEventSessionRepository(self.uow.conn)
        self.seats = SqliteSeatInventory(self.uow.conn)
        self.registrations = SqliteRegistrationRepository(self.uow.conn)
        self.idempotency = SqliteIdempotencyStore(self.uow.conn)
        self.outbox = RecordingOutbox()
        self.authoring = EventAuthoringService(
            events=self.events, sessions=self.sessions, audit=self.audit
        )
        self.review = EventReviewService(
            events=self.events, audit=self.audit, outbox=self.outbox
        )
        self.service = RegistrationService(
            events=self.events,
            sessions=self.sessions,
            registrations=self.registrations,
            seats=self.seats,
            idempotency=self.idempotency,
            access=self.access,
            users=self.users,
            outbox=self.outbox,
            audit=self.audit,
        )
        self.organizer = self.make_user("org", Role.ORGANIZER)
        self.organizer_actor = self.actor_for(self.organizer)
        self.admin = self.make_user("admin", Role.ADMIN)
        self.admin_actor = self.actor_for(self.admin)
        self.alice = self.make_user("alice")
        self.bob = self.make_user("bob")
        self.carol = self.make_user("carol")
        self.dave = self.make_user("dave")
        self.event, self.session = self.create_event(capacity=10)

    def create_event(self, capacity: int = 10):
        command = CreateEventCommand(
            title="城市音乐会",
            category="音乐",
            location="中心广场",
            description="简介",
            cover_url=None,
            sale_start_at=NOW - timedelta(hours=1),
            registration_deadline=NOW + timedelta(hours=1),
            sessions=(
                SessionDraft(
                    start_at=NOW + timedelta(hours=2),
                    end_at=NOW + timedelta(hours=4),
                    location="中心广场",
                    capacity=capacity,
                    ticket_types=(
                        TicketTypeDraft(
                            name="普通票", price=Decimal("10.00"), quota=capacity
                        ),
                    ),
                ),
            ),
            now=NOW,
        )
        event = self.authoring.create_draft(command, self.organizer_actor)
        self.authoring.submit_for_review(event.id, self.organizer_actor, NOW)
        self.review.approve(event.id, "通过", self.admin_actor, NOW)
        session = self.sessions.list_by_event(event.id)[0]
        return self.events.get(event.id), session

    def submit_registration(
        self,
        beneficiaries: tuple[str, ...] = ("alice",),
        key: str = "key-1",
        purchaser: str | None = None,
        now=NOW,
    ):
        purchaser_user = self.users.find_user_by_account(purchaser or beneficiaries[0])
        beneficiary_ids = tuple(
            self.users.find_user_by_account(name).id for name in beneficiaries
        )
        return self.service.register(
            RegisterCommand(
                event_id=self.event.id,
                session_id=self.session.id,
                ticket_type_id=self.session.ticket_types[0].id,
                beneficiaries=beneficiary_ids,
                request_id=key,
                now=now,
            ),
            self.actor_for(purchaser_user),
        )

    def test_register_confirms_seat_and_enqueues_notification(self) -> None:
        result = self.submit_registration()

        self.assertFalse(result.replayed)
        self.assertEqual(result.outcomes[0].status, RegistrationOutcomeStatus.REGISTERED)
        self.assertEqual(result.outcomes[0].seat_no, 1)

        stored = self.registrations.find_active(self.session.id, self.alice.id)
        self.assertEqual(stored.status, RegistrationStatus.REGISTERED)
        self.assertEqual(self.seats.snapshot(self.session.id).booked, 1)
        confirmed = [
            item
            for item in self.outbox.events
            if item.event_type == "RegistrationConfirmed"
        ]
        self.assertEqual(len(confirmed), 1)
        self.assertEqual(confirmed[0].payload["participant_id"], str(self.alice.id))

    def test_idempotent_replay_returns_original_result(self) -> None:
        first = self.submit_registration(key="same-key")
        second = self.submit_registration(key="same-key")

        self.assertTrue(second.replayed)
        self.assertEqual(first.outcomes, second.outcomes)
        self.assertEqual(
            len(self.registrations.list_by_session(self.session.id)), 1
        )

    def test_same_participant_cannot_register_twice(self) -> None:
        self.submit_registration(key="one")
        second = self.submit_registration(key="two")

        self.assertEqual(
            second.outcomes[0].status,
            RegistrationOutcomeStatus.ALREADY_REGISTERED,
        )
        self.assertEqual(
            len(self.registrations.list_by_session(self.session.id)), 1
        )

    def test_more_than_three_beneficiaries_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            self.submit_registration(beneficiaries=("alice", "bob", "carol", "dave"))

    def test_proxy_registration_creates_independent_records(self) -> None:
        result = self.submit_registration(
            beneficiaries=("bob", "carol"), key="proxy", purchaser="alice"
        )

        self.assertEqual(len(result.outcomes), 2)
        records = self.registrations.list_by_session(self.session.id)
        self.assertEqual(len(records), 2)
        self.assertEqual(len({record.qr_nonce for record in records}), 2)
        self.assertEqual(
            {record.purchaser_id for record in records}, {self.alice.id}
        )

    def test_blacklisted_participant_cannot_register(self) -> None:
        self.access.add_blacklist(
            BlacklistEntry(
                organizer_id=self.organizer.id,
                participant_id=self.alice.id,
                reason="多次爽约",
                created_at=NOW,
            )
        )

        with self.assertRaises(PermissionDenied):
            self.submit_registration()

    def test_full_session_goes_to_waitlist(self) -> None:
        event, session = self.create_event(capacity=1)
        self.event, self.session = event, session

        self.submit_registration(beneficiaries=("alice",), key="a")
        second = self.submit_registration(beneficiaries=("bob",), key="b")

        self.assertEqual(
            second.outcomes[0].status, RegistrationOutcomeStatus.WAITLISTED
        )
        self.assertEqual(second.outcomes[0].waitlist_no, 1)
        self.assertEqual(self.seats.snapshot(session.id).booked, 1)

    def test_register_after_deadline_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            self.submit_registration(now=NOW + timedelta(hours=2))

    def test_purchaser_must_be_participant(self) -> None:
        with self.assertRaises(PermissionDenied):
            self.service.register(
                RegisterCommand(
                    event_id=self.event.id,
                    session_id=self.session.id,
                    ticket_type_id=self.session.ticket_types[0].id,
                    beneficiaries=(self.alice.id,),
                    request_id="org-key",
                    now=NOW,
                ),
                self.organizer_actor,
            )


if __name__ == "__main__":
    unittest.main()
