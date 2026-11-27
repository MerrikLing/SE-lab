import unittest
from datetime import timedelta

from ticketing.adapters.payment import SimulatedPaymentGateway
from ticketing.catalog.services import EventLifecycleService
from ticketing.registration.invalidation import RegistrationInvalidationService
from ticketing.shared.errors import (
    IllegalTransition,
    PermissionDenied,
    ValidationError,
)
from ticketing.shared.types import (
    EventStatus,
    PaymentStatus,
    RegistrationStatus,
    Role,
)

from tests.registration.base import RegistrationTestBase
from tests.support import NOW


class EventLifecycleServiceTest(RegistrationTestBase):
    def setUp(self) -> None:
        super().setUp()
        self.payments = SimulatedPaymentGateway()
        self.invalidation = RegistrationInvalidationService(
            self.registrations, self.payments
        )
        self.lifecycle = EventLifecycleService(
            events=self.events,
            sessions=self.sessions,
            seats=self.seats,
            invalidation=self.invalidation,
            outbox=self.outbox,
            audit=self.audit,
        )

    def register_pair(self):
        self.create_event(capacity=1)
        alice = self.submit_registration(key="a").outcomes[0]
        bob = self.submit_registration(beneficiaries=("bob",), key="b").outcomes[0]
        return alice, bob

    def test_cancel_event_invalidates_registrations_and_refunds(self) -> None:
        alice, bob = self.register_pair()

        result = self.lifecycle.cancel_event(
            self.event.id, "天气原因", self.organizer_actor, NOW
        )

        self.assertEqual(result.event.status, EventStatus.CANCELLED)
        self.assertEqual((result.invalidated, result.refunded), (2, 2))
        self.assertEqual(result.skipped_terminal, 0)
        self.assertEqual(
            self.registrations.get(alice.registration_id).status,
            RegistrationStatus.INVALIDATED,
        )
        self.assertEqual(
            self.registrations.get(bob.registration_id).status,
            RegistrationStatus.INVALIDATED,
        )
        self.assertEqual(
            self.registrations.get(alice.registration_id).payment_status,
            PaymentStatus.REFUNDED,
        )
        self.assertEqual(
            self.registrations.get(bob.registration_id).payment_status,
            PaymentStatus.REFUNDED,
        )
        snapshot = self.seats.snapshot(self.session.id)
        self.assertEqual(snapshot.booked, 0)
        self.assertEqual(sum(snapshot.ticket_sold.values()), 0)
        self.assertIn(
            "EventCancelled",
            [event.event_type for event in self.outbox.events],
        )

    def test_cancel_event_after_session_started_is_rejected(self) -> None:
        with self.assertRaises(IllegalTransition):
            self.lifecycle.cancel_event(
                self.event.id,
                "太晚",
                self.organizer_actor,
                NOW + timedelta(hours=3),
            )

    def test_cancel_ended_event_is_rejected(self) -> None:
        self.event.finish(NOW)
        self.events.save(self.event)

        with self.assertRaises(IllegalTransition):
            self.lifecycle.cancel_event(
                self.event.id, "太晚", self.organizer_actor, NOW
            )

    def test_non_owner_cannot_cancel(self) -> None:
        other = self.make_user("other", Role.ORGANIZER)

        with self.assertRaises(PermissionDenied):
            self.lifecycle.cancel_event(
                self.event.id, "原因", self.actor_for(other), NOW
            )

    def test_blank_reason_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            self.lifecycle.cancel_event(
                self.event.id, "  ", self.organizer_actor, NOW
            )

    def test_terminal_registration_is_skipped(self) -> None:
        alice, _bob = self.register_pair()
        self.service.cancel(alice.registration_id, self.actor_for(self.alice), NOW)

        result = self.lifecycle.cancel_event(
            self.event.id, "天气原因", self.organizer_actor, NOW
        )

        self.assertEqual(result.invalidated, 1)
        self.assertEqual(result.refunded, 1)
        self.assertEqual(result.skipped_terminal, 1)
        self.assertEqual(
            self.registrations.get(alice.registration_id).payment_status,
            PaymentStatus.PAID,
        )

    def test_invalidation_is_idempotent(self) -> None:
        self.register_pair()

        first = self.invalidation.invalidate_for_event(
            self.event.id, "活动取消", NOW
        )
        second = self.invalidation.invalidate_for_event(
            self.event.id, "活动取消", NOW
        )

        self.assertEqual((first.invalidated, first.refunded), (2, 2))
        self.assertEqual(
            (second.invalidated, second.refunded, second.skipped_terminal),
            (0, 0, 2),
        )


if __name__ == "__main__":
    unittest.main()
