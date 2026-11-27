import unittest
from datetime import timedelta

from ticketing.adapters.qr import HmacQrCodec
from ticketing.attendance.dto import CheckInOutcome
from ticketing.attendance.services import CheckInService
from ticketing.identity.domain import SessionAssignment
from ticketing.shared.dto import TicketToken
from ticketing.shared.errors import (
    InvalidTicket,
    PermissionDenied,
    ValidationError,
)
from ticketing.shared.types import (
    CheckInMethod,
    EventSessionId,
    RegistrationStatus,
    Role,
)

from tests.registration.base import RegistrationTestBase
from tests.support import NOW


class CheckInServiceTest(RegistrationTestBase):
    def setUp(self) -> None:
        super().setUp()
        self.inspector = self.make_user("inspector", Role.INSPECTOR)
        self.other_inspector = self.make_user("inspector2", Role.INSPECTOR)
        self.codec = HmacQrCodec(b"test-secret")
        self.checkin = CheckInService(
            registrations=self.registrations,
            sessions=self.sessions,
            access=self.access,
            codec=self.codec,
            audit=self.audit,
        )
        self.assign(self.inspector)

    def assign(self, inspector) -> None:
        self.access.add_assignment(
            SessionAssignment(
                session_id=self.session.id,
                inspector_id=inspector.id,
                assigned_by=self.organizer.id,
                assigned_at=NOW,
            )
        )

    def register_alice(self):
        outcome = self.submit_registration().outcomes[0]
        return self.registrations.get(outcome.registration_id)

    def token_for(self, registration, session_id=None) -> str:
        return self.codec.sign(
            TicketToken(
                registration_id=registration.id,
                session_id=session_id or registration.session_id,
                nonce=registration.qr_nonce,
                issued_at=NOW,
            )
        )

    def test_scan_checks_in_and_repeat_is_idempotent(self) -> None:
        registration = self.register_alice()
        raw = self.token_for(registration)

        first = self.checkin.scan(
            raw, self.session.id, self.actor_for(self.inspector), NOW
        )
        second = self.checkin.scan(
            raw, self.session.id, self.actor_for(self.inspector), NOW
        )

        self.assertIs(first.outcome, CheckInOutcome.CHECKED_IN)
        self.assertIs(second.outcome, CheckInOutcome.ALREADY_CHECKED_IN)
        stored = self.registrations.get(registration.id)
        self.assertEqual(stored.status, RegistrationStatus.CHECKED_IN)
        self.assertEqual(stored.check_in.method, CheckInMethod.SCAN)
        count = self.uow.conn.execute(
            "SELECT COUNT(*) FROM check_in WHERE registration_id = ?",
            (str(registration.id),),
        ).fetchone()[0]
        self.assertEqual(count, 1)

    def test_tampered_code_is_rejected_before_touching_db(self) -> None:
        registration = self.register_alice()
        raw = self.token_for(registration)
        tampered = raw[:-1] + ("0" if raw[-1] != "0" else "1")

        with self.assertRaises(InvalidTicket):
            self.checkin.scan(
                tampered, self.session.id, self.actor_for(self.inspector), NOW
            )
        self.assertEqual(
            self.registrations.get(registration.id).status,
            RegistrationStatus.REGISTERED,
        )

    def test_wrong_session_code_is_rejected(self) -> None:
        registration = self.register_alice()
        raw = self.token_for(registration, EventSessionId("other"))

        with self.assertRaises(InvalidTicket):
            self.checkin.scan(
                raw, self.session.id, self.actor_for(self.inspector), NOW
            )

    def test_unassigned_inspector_is_denied(self) -> None:
        registration = self.register_alice()
        raw = self.token_for(registration)

        with self.assertRaises(PermissionDenied):
            self.checkin.scan(
                raw, self.session.id, self.actor_for(self.other_inspector), NOW
            )

    def test_waitlisted_registration_cannot_check_in(self) -> None:
        self.create_event(capacity=1)
        self.assign(self.inspector)
        self.submit_registration(key="a")
        bob = self.submit_registration(beneficiaries=("bob",), key="b").outcomes[0]
        registration = self.registrations.get(bob.registration_id)

        with self.assertRaises(ValidationError):
            self.checkin.scan(
                self.token_for(registration),
                self.session.id,
                self.actor_for(self.inspector),
                NOW,
            )

    def test_make_up_check_in_within_two_hours(self) -> None:
        registration = self.register_alice()
        registration.mark_absent(NOW)
        self.registrations.save(registration)

        result = self.checkin.make_up(
            registration.id,
            "迟到补签",
            self.actor_for(self.inspector),
            NOW + timedelta(hours=5),
        )

        self.assertIs(result.outcome, CheckInOutcome.CHECKED_IN)
        stored = self.registrations.get(registration.id)
        self.assertEqual(stored.status, RegistrationStatus.CHECKED_IN)
        self.assertEqual(stored.check_in.method, CheckInMethod.MAKEUP)
        self.assertEqual(stored.check_in.note, "迟到补签")

    def test_make_up_outside_window_is_rejected(self) -> None:
        registration = self.register_alice()
        registration.mark_absent(NOW)
        self.registrations.save(registration)

        with self.assertRaises(ValidationError):
            self.checkin.make_up(
                registration.id,
                "太晚",
                self.actor_for(self.inspector),
                NOW + timedelta(hours=7),
            )

    def test_make_up_requires_absent_status(self) -> None:
        registration = self.register_alice()

        with self.assertRaises(ValidationError):
            self.checkin.make_up(
                registration.id,
                "原因",
                self.actor_for(self.inspector),
                NOW + timedelta(hours=5),
            )

    def test_make_up_requires_reason(self) -> None:
        registration = self.register_alice()
        registration.mark_absent(NOW)
        self.registrations.save(registration)

        with self.assertRaises(ValidationError):
            self.checkin.make_up(
                registration.id,
                " ",
                self.actor_for(self.inspector),
                NOW + timedelta(hours=5),
            )


if __name__ == "__main__":
    unittest.main()
