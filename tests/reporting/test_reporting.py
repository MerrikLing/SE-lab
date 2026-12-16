import unittest
from datetime import timedelta
from decimal import Decimal

from ticketing.adapters.export import CsvRosterExporter
from ticketing.adapters.sqlite.export_repo import SqliteExportRequestRepository
from ticketing.adapters.sqlite.reporting_read import SqliteReportingReadPort
from ticketing.reporting.services import ReportingService
from ticketing.shared.dto import RosterRow
from ticketing.shared.errors import PermissionDenied, ValidationError
from ticketing.shared.types import (
    CheckInMethod,
    EventSessionId,
    ExportScope,
    ExportStatus,
    RegistrationId,
    RegistrationStatus,
    Role,
)

from tests.registration.base import RegistrationTestBase
from tests.support import NOW


class ReportingServiceTest(RegistrationTestBase):
    def setUp(self) -> None:
        super().setUp()
        self.inspector = self.make_user("inspector", Role.INSPECTOR)
        self.read = SqliteReportingReadPort(self.uow.conn)
        self.exports = SqliteExportRequestRepository(self.uow.conn)
        self.reporting = ReportingService(
            events=self.events,
            sessions=self.sessions,
            read=self.read,
            export_requests=self.exports,
            exporter=CsvRosterExporter(),
            audit=self.audit,
        )
        self.create_event(capacity=3)
        self.submit_registration(key="alice")
        self.submit_registration(beneficiaries=("bob",), key="bob")

    def check_in(self, account) -> None:
        user = self.users.find_user_by_account(account)
        registration = self.registrations.find_active(self.session.id, user.id)
        registration.check_in_now(self.inspector.id, CheckInMethod.SCAN, NOW)
        self.registrations.save(registration)

    def test_masked_export_masks_phone(self) -> None:
        file = self.reporting.export_roster(
            self.event.id, "csv", ExportScope.MASKED, self.organizer_actor, NOW
        )

        text = file.content.decode("utf-8-sig")
        self.assertIn("138****0000", text)
        self.assertNotIn("13800000000", text)
        self.assertTrue(text.startswith("报名号"))

    def test_csv_export_escapes_formula_cells(self) -> None:
        row = RosterRow(
            registration_id=RegistrationId("r1"),
            participant_name="=1+1",
            phone="+12345678901",
            status=RegistrationStatus.REGISTERED,
            ticket_type="@ticket",
            session_id=EventSessionId("s1"),
            waitlist_no=None,
            checked_in_at=None,
        )
        file = CsvRosterExporter().render([row], "csv", ExportScope.MASKED)
        text = file.content.decode("utf-8-sig")
        self.assertIn("'=1+1", text)
        self.assertIn("'+12345678901", text)
        self.assertIn("'@ticket", text)

    def test_full_export_requires_approved_request(self) -> None:
        with self.assertRaises(PermissionDenied):
            self.reporting.export_roster(
                self.event.id, "csv", ExportScope.FULL, self.organizer_actor, NOW
            )

        request = self.reporting.request_full_export(
            self.event.id, "活动复盘", self.organizer_actor, NOW
        )
        self.assertEqual(request.status, ExportStatus.PENDING)
        self.reporting.approve_full_export(
            request.id, True, "同意", self.admin_actor, NOW
        )

        file = self.reporting.export_roster(
            self.event.id, "csv", ExportScope.FULL, self.organizer_actor, NOW
        )
        text = file.content.decode("utf-8-sig")
        self.assertIn("13800000000", text)

    def test_export_requires_event_owner(self) -> None:
        other = self.make_user("other", Role.ORGANIZER)

        with self.assertRaises(PermissionDenied):
            self.reporting.export_roster(
                self.event.id,
                "csv",
                ExportScope.MASKED,
                self.actor_for(other),
                NOW,
            )

    def test_full_export_request_requires_purpose(self) -> None:
        with self.assertRaises(ValidationError):
            self.reporting.request_full_export(
                self.event.id, "  ", self.organizer_actor, NOW
            )

    def test_approve_full_export_requires_admin(self) -> None:
        request = self.reporting.request_full_export(
            self.event.id, "活动复盘", self.organizer_actor, NOW
        )

        with self.assertRaises(PermissionDenied):
            self.reporting.approve_full_export(
                request.id, True, "同意", self.organizer_actor, NOW
            )

    def test_session_and_event_statistics(self) -> None:
        self.check_in("alice")
        bob = self.users.find_user_by_account("bob")
        registration = self.registrations.find_active(self.session.id, bob.id)
        registration.mark_absent(NOW)
        self.registrations.save(registration)

        session_stats = self.reporting.statistics(
            None, self.session.id, self.organizer_actor
        )
        self.assertEqual(
            (
                session_stats.capacity,
                session_stats.booked,
                session_stats.remaining,
                session_stats.waitlisted,
                session_stats.checked_in,
                session_stats.absent,
            ),
            (3, 2, 1, 0, 1, 1),
        )
        self.assertEqual(session_stats.participation_rate, Decimal("0.50"))

        event_stats = self.reporting.statistics(
            self.event.id, None, self.organizer_actor
        )
        self.assertEqual((event_stats.total_booked, event_stats.total_checked_in), (2, 1))
        self.assertEqual(event_stats.participation_rate, Decimal("0.50"))

    def test_platform_rate_excludes_cancelled_registrations(self) -> None:
        self.check_in("alice")
        bob = self.users.find_user_by_account("bob")
        registration = self.registrations.find_active(self.session.id, bob.id)
        self.service.cancel(registration.id, self.actor_for(bob), NOW)

        stats = self.reporting.platform_stats(
            NOW - timedelta(hours=1), NOW + timedelta(hours=1), self.admin_actor
        )

        self.assertEqual((stats.registrations, stats.checked_in), (2, 1))
        self.assertEqual(stats.participation_rate, Decimal("1.00"))

    def test_platform_stats_requires_admin(self) -> None:
        stats = self.reporting.platform_stats(
            NOW - timedelta(hours=1), NOW + timedelta(hours=1), self.admin_actor
        )
        self.assertEqual((stats.activities, stats.registrations), (2, 2))

        with self.assertRaises(PermissionDenied):
            self.reporting.platform_stats(
                NOW - timedelta(hours=1),
                NOW + timedelta(hours=1),
                self.organizer_actor,
            )


if __name__ == "__main__":
    unittest.main()
