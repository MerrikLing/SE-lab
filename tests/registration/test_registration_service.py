import unittest
from datetime import timedelta

from ticketing.identity.domain import BlacklistEntry
from ticketing.registration.domain import Registration
from ticketing.registration.dto import RegisterCommand, RegistrationOutcomeStatus
from ticketing.shared.dto import AuditFilter
from ticketing.shared.errors import ConflictError, PermissionDenied, ValidationError
from ticketing.shared.types import RegistrationId, RegistrationStatus

from tests.registration.base import RegistrationTestBase
from tests.support import NOW


class RegistrationServiceTest(RegistrationTestBase):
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

        entries = self.audit.query(
            AuditFilter(
                target_type="event_session", target_id=str(self.session.id)
            ),
            self.admin_actor,
        )
        created = next(
            item for item in entries.items if item.action == "registration:create"
        )
        self.assertEqual(len(created.after["outcomes"]), 1)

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

    def test_duplicate_active_registration_is_rejected_by_repository(self) -> None:
        self.submit_registration()
        duplicate = Registration.create_confirmed(
            id=RegistrationId("duplicate"),
            event_id=self.event.id,
            session_id=self.session.id,
            ticket_type_id=self.session.ticket_types[0].id,
            participant_id=self.alice.id,
            purchaser_id=self.alice.id,
            seat_no=2,
            qr_nonce="duplicate",
            now=NOW,
        )

        with self.assertRaises(ConflictError):
            self.registrations.add(duplicate)

    def test_more_than_three_beneficiaries_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            self.submit_registration(
                beneficiaries=("alice", "bob", "carol", "dave")
            )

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
        self.create_event(capacity=1)

        self.submit_registration(beneficiaries=("alice",), key="a")
        second = self.submit_registration(beneficiaries=("bob",), key="b")

        self.assertEqual(
            second.outcomes[0].status, RegistrationOutcomeStatus.WAITLISTED
        )
        self.assertEqual(second.outcomes[0].waitlist_no, 1)
        self.assertEqual(self.seats.snapshot(self.session.id).booked, 1)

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
