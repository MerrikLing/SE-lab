import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from ticketing.registration.domain import CheckIn, Registration
from ticketing.registration.policies import (
    BeneficiaryPolicy,
    CheckInWindowPolicy,
    ContactMasker,
    ParticipationRatePolicy,
    RegistrationStateMachine,
)
from ticketing.shared.errors import IllegalTransition, ValidationError
from ticketing.shared.types import (
    CancelOutcome,
    CheckInMethod,
    EventId,
    EventSessionId,
    InvalidateOutcome,
    PaymentStatus,
    RefundOutcome,
    RegistrationId,
    RegistrationStatus,
    TicketTypeId,
    TransitionOverride,
    UserId,
)

NOW = datetime(2026, 1, 10, 12, 0, tzinfo=timezone.utc)


def confirmed() -> Registration:
    return Registration.create_confirmed(
        id=RegistrationId("r1"),
        event_id=EventId("e1"),
        session_id=EventSessionId("s1"),
        ticket_type_id=TicketTypeId("t1"),
        participant_id=UserId("alice"),
        purchaser_id=UserId("alice"),
        seat_no=1,
        qr_nonce="nonce",
        now=NOW,
    )


def waitlisted() -> Registration:
    return Registration.create_waitlisted(
        id=RegistrationId("r2"),
        event_id=EventId("e1"),
        session_id=EventSessionId("s1"),
        ticket_type_id=TicketTypeId("t1"),
        participant_id=UserId("bob"),
        purchaser_id=UserId("bob"),
        waitlist_no=1,
        qr_nonce="nonce",
        now=NOW,
    )


class FactoryTest(unittest.TestCase):
    def test_confirmed_registration_is_paid_with_simulated_ref(self) -> None:
        item = confirmed()
        self.assertEqual(item.status, RegistrationStatus.REGISTERED)
        self.assertEqual(item.payment_status, PaymentStatus.PAID)
        self.assertEqual(item.payment_ref, "sim:r1")
        self.assertTrue(item.is_active)

    def test_waitlisted_registration_keeps_sequence_and_is_paid(self) -> None:
        item = waitlisted()
        self.assertEqual(item.status, RegistrationStatus.WAITLISTED)
        self.assertEqual(item.waitlist_no, 1)
        self.assertIsNone(item.seat_no)
        self.assertEqual(item.payment_status, PaymentStatus.PAID)


class RegistrationStateMachineTest(unittest.TestCase):
    def test_waitlisted_can_promote_but_not_check_in(self) -> None:
        RegistrationStateMachine.ensure(
            RegistrationStatus.WAITLISTED, RegistrationStatus.REGISTERED
        )
        with self.assertRaises(IllegalTransition):
            RegistrationStateMachine.ensure(
                RegistrationStatus.WAITLISTED, RegistrationStatus.CHECKED_IN
            )

    def test_absent_to_checked_in_requires_override(self) -> None:
        with self.assertRaises(IllegalTransition):
            RegistrationStateMachine.ensure(
                RegistrationStatus.ABSENT, RegistrationStatus.CHECKED_IN
            )
        RegistrationStateMachine.ensure(
            RegistrationStatus.ABSENT,
            RegistrationStatus.CHECKED_IN,
            TransitionOverride.MANUAL_CHECK_IN,
        )

    def test_terminal_states_cannot_transition(self) -> None:
        for current in (
            RegistrationStatus.CHECKED_IN,
            RegistrationStatus.CANCELLED,
            RegistrationStatus.INVALIDATED,
        ):
            with self.assertRaises(IllegalTransition):
                RegistrationStateMachine.ensure(
                    current, RegistrationStatus.REGISTERED
                )


class RegistrationLifecycleTest(unittest.TestCase):
    def test_promote_moves_waitlisted_to_registered(self) -> None:
        item = waitlisted()
        item.promote(4, NOW)
        self.assertEqual(item.status, RegistrationStatus.REGISTERED)
        self.assertEqual(item.seat_no, 4)

    def test_cancel_is_idempotent_after_cancellation(self) -> None:
        item = confirmed()
        self.assertEqual(
            item.cancel(UserId("alice"), "自己取消", NOW), CancelOutcome.CANCELLED
        )
        self.assertEqual(
            item.cancel(UserId("alice"), "自己取消", NOW),
            CancelOutcome.ALREADY_TERMINAL,
        )

    def test_checked_in_cannot_be_cancelled(self) -> None:
        item = confirmed()
        item.check_in_now(UserId("inspector"), CheckInMethod.SCAN, NOW)
        with self.assertRaises(IllegalTransition):
            item.cancel(UserId("alice"), "取消", NOW)

    def test_invalidate_active_registration(self) -> None:
        item = confirmed()
        self.assertEqual(
            item.invalidate("活动取消", NOW), InvalidateOutcome.INVALIDATED
        )
        self.assertEqual(item.status, RegistrationStatus.INVALIDATED)
        self.assertEqual(
            item.invalidate("活动取消", NOW), InvalidateOutcome.ALREADY_INVALID
        )

    def test_check_in_creates_exactly_one_check_in(self) -> None:
        item = confirmed()
        check_in = item.check_in_now(UserId("inspector"), CheckInMethod.SCAN, NOW)

        self.assertIsInstance(check_in, CheckIn)
        self.assertEqual(item.status, RegistrationStatus.CHECKED_IN)
        self.assertEqual(item.check_in, check_in)
        with self.assertRaises(IllegalTransition):
            item.check_in_now(UserId("inspector"), CheckInMethod.SCAN, NOW)

    def test_make_up_check_in_records_reason_and_method(self) -> None:
        item = confirmed()
        item.mark_absent(NOW)

        check_in = item.make_up_check_in(UserId("inspector"), "迟到补签", NOW)

        self.assertEqual(item.status, RegistrationStatus.CHECKED_IN)
        self.assertEqual(check_in.method, CheckInMethod.MAKEUP)
        self.assertEqual(check_in.note, "迟到补签")

    def test_refund_is_idempotent(self) -> None:
        item = confirmed()
        self.assertEqual(item.refund(NOW), RefundOutcome.REFUNDED)
        self.assertEqual(item.payment_status, PaymentStatus.REFUNDED)
        self.assertEqual(item.refund(NOW), RefundOutcome.ALREADY_REFUNDED)


class PolicyTest(unittest.TestCase):
    def test_beneficiary_limit(self) -> None:
        policy = BeneficiaryPolicy()
        policy.validate(UserId("buyer"), [UserId("a"), UserId("b"), UserId("c")])
        with self.assertRaises(ValidationError):
            policy.validate(
                UserId("buyer"),
                [UserId("a"), UserId("b"), UserId("c"), UserId("d")],
            )
        with self.assertRaises(ValidationError):
            policy.validate(UserId("buyer"), [])

    def test_check_in_window_is_two_hours_after_end(self) -> None:
        policy = CheckInWindowPolicy()
        self.assertTrue(policy.is_open(NOW, NOW + timedelta(hours=1)))
        self.assertFalse(policy.is_open(NOW, NOW + timedelta(hours=3)))
        self.assertFalse(policy.is_open(NOW, NOW - timedelta(minutes=1)))

    def test_participation_rate_uses_effective_registrations(self) -> None:
        policy = ParticipationRatePolicy()
        self.assertEqual(policy.compute(6, 10), Decimal("0.60"))
        self.assertEqual(policy.compute(0, 0), Decimal("0"))

    def test_contact_masker_hides_middle_digits(self) -> None:
        masker = ContactMasker()
        self.assertEqual(masker.mask("13800000000"), "138****0000")
        self.assertEqual(masker.mask("123"), "****")

    def test_contact_masker_hides_short_numbers_completely(self) -> None:
        masker = ContactMasker()
        for phone in ("1234567", "12345678", "1234567890"):
            with self.subTest(phone=phone):
                self.assertEqual(masker.mask(phone), "****")


if __name__ == "__main__":
    unittest.main()
