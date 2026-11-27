import unittest

from ticketing.shared.dto import AuditFilter
from ticketing.shared.errors import IllegalTransition, PermissionDenied, ValidationError
from ticketing.shared.types import (
    CancelOutcome,
    CheckInMethod,
    PaymentStatus,
    RegistrationStatus,
    Role,
)

from tests.registration.base import RegistrationTestBase
from tests.support import NOW


class CancellationTest(RegistrationTestBase):
    def test_cancel_registered_promotes_first_waitlisted(self) -> None:
        self.create_event(capacity=1)
        alice = self.submit_registration(key="a").outcomes[0]
        bob = self.submit_registration(beneficiaries=("bob",), key="b").outcomes[0]

        result = self.service.cancel(
            alice.registration_id, self.actor_for(self.alice), NOW
        )

        self.assertIs(result.outcome, CancelOutcome.CANCELLED)
        self.assertEqual(result.promoted_registration_id, bob.registration_id)
        self.assertEqual(result.promoted_seat_no, 1)
        self.assertEqual(
            self.registrations.get(alice.registration_id).status,
            RegistrationStatus.CANCELLED,
        )
        promoted = self.registrations.get(bob.registration_id)
        self.assertEqual(promoted.status, RegistrationStatus.REGISTERED)
        self.assertEqual(promoted.seat_no, 1)
        self.assertEqual(self.seats.snapshot(self.session.id).booked, 1)
        self.assertIn(
            "RegistrationPromoted",
            [event.event_type for event in self.outbox.events],
        )
        entries = self.audit.query(
            AuditFilter(
                target_type="registration", target_id=str(bob.registration_id)
            ),
            self.admin_actor,
        )
        self.assertIn(
            "registration:promote", [item.action for item in entries.items]
        )

    def test_cancel_waitlisted_refunds_without_releasing_seat(self) -> None:
        self.create_event(capacity=1)
        self.submit_registration(key="a")
        bob = self.submit_registration(beneficiaries=("bob",), key="b").outcomes[0]

        self.service.cancel(bob.registration_id, self.actor_for(self.bob), NOW)

        record = self.registrations.get(bob.registration_id)
        self.assertEqual(record.status, RegistrationStatus.CANCELLED)
        self.assertEqual(record.payment_status, PaymentStatus.REFUNDED)
        self.assertEqual(self.seats.snapshot(self.session.id).booked, 1)
        alice_record = self.registrations.find_active(self.session.id, self.alice.id)
        self.assertEqual(alice_record.payment_status, PaymentStatus.PAID)

    def test_cancel_checked_in_is_rejected(self) -> None:
        inspector = self.make_user("inspector", Role.INSPECTOR)
        alice = self.submit_registration().outcomes[0]
        record = self.registrations.get(alice.registration_id)
        record.check_in_now(inspector.id, CheckInMethod.SCAN, NOW)
        self.registrations.save(record)

        with self.assertRaises(IllegalTransition):
            self.service.cancel(
                alice.registration_id, self.actor_for(self.alice), NOW
            )

    def test_cancel_twice_is_idempotent(self) -> None:
        alice = self.submit_registration().outcomes[0]

        self.service.cancel(alice.registration_id, self.actor_for(self.alice), NOW)
        second = self.service.cancel(
            alice.registration_id, self.actor_for(self.alice), NOW
        )

        self.assertIs(second.outcome, CancelOutcome.ALREADY_TERMINAL)

    def test_purchaser_can_cancel_proxy_registration(self) -> None:
        bob = self.submit_registration(
            beneficiaries=("bob",), key="proxy", purchaser="alice"
        ).outcomes[0]

        result = self.service.cancel(
            bob.registration_id, self.actor_for(self.alice), NOW
        )

        self.assertIs(result.outcome, CancelOutcome.CANCELLED)

    def test_other_participant_cannot_cancel(self) -> None:
        alice = self.submit_registration().outcomes[0]

        with self.assertRaises(PermissionDenied):
            self.service.cancel(
                alice.registration_id, self.actor_for(self.carol), NOW
            )

    def test_promote_available_after_quota_increase(self) -> None:
        self.create_event(capacity=2, quota=1)
        self.submit_registration(key="a")
        bob = self.submit_registration(beneficiaries=("bob",), key="b").outcomes[0]
        self.uow.conn.execute(
            "UPDATE ticket_type SET quota = 2 WHERE session_id = ?",
            (str(self.session.id),),
        )

        promoted = self.service.promote_available(self.session.id, NOW)

        self.assertEqual(promoted, 1)
        record = self.registrations.get(bob.registration_id)
        self.assertEqual(record.status, RegistrationStatus.REGISTERED)
        self.assertEqual(record.seat_no, 2)
        self.assertEqual(self.seats.snapshot(self.session.id).booked, 2)
        entries = self.audit.query(
            AuditFilter(
                target_type="registration", target_id=str(bob.registration_id)
            ),
            self.admin_actor,
        )
        self.assertIn(
            "registration:promote", [item.action for item in entries.items]
        )

    def test_show_ticket_signs_registration_nonce(self) -> None:
        alice = self.submit_registration().outcomes[0]

        raw = self.service.show_ticket(
            alice.registration_id, self.actor_for(self.alice), NOW
        )

        self.assertTrue(raw.startswith("qr:"))
        token = self.qr_codec.tokens[-1]
        self.assertEqual(token.registration_id, alice.registration_id)
        self.assertEqual(token.session_id, self.session.id)

    def test_waitlisted_ticket_is_not_available(self) -> None:
        self.create_event(capacity=1)
        self.submit_registration(key="a")
        bob = self.submit_registration(beneficiaries=("bob",), key="b").outcomes[0]

        with self.assertRaises(ValidationError):
            self.service.show_ticket(
                bob.registration_id, self.actor_for(self.bob), NOW
            )

    def test_show_ticket_denies_other_participant(self) -> None:
        alice = self.submit_registration().outcomes[0]

        with self.assertRaises(PermissionDenied):
            self.service.show_ticket(
                alice.registration_id, self.actor_for(self.carol), NOW
            )

    def test_list_my_includes_own_and_proxy_registrations(self) -> None:
        self.create_event(capacity=3)
        self.submit_registration(key="own")
        self.submit_registration(
            beneficiaries=("bob",), key="proxy", purchaser="alice"
        )

        mine = self.service.list_my(self.actor_for(self.alice))
        self.assertEqual(len({record.id for record in mine}), 2)
        self.assertEqual(len(self.service.list_my(self.actor_for(self.bob))), 1)


if __name__ == "__main__":
    unittest.main()
