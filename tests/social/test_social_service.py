import unittest
from decimal import Decimal

from ticketing.adapters.sqlite.engagement_repo import SqliteEngagementRepository
from ticketing.catalog.services import EventReviewService
from ticketing.shared.dto import PageRequest
from ticketing.shared.errors import (
    ConflictError,
    PermissionDenied,
    ValidationError,
)
from ticketing.shared.types import (
    CheckInMethod,
    ReportDecision,
    ReportStatus,
    Role,
    Visibility,
)
from ticketing.social.services import SocialService

from tests.registration.base import RegistrationTestBase
from tests.support import NOW


class SocialServiceTest(RegistrationTestBase):
    def setUp(self) -> None:
        super().setUp()
        self.inspector = self.make_user("inspector", Role.INSPECTOR)
        self.engagement = SqliteEngagementRepository(self.uow.conn)
        self.review = EventReviewService(
            events=self.events,
            audit=self.audit,
            outbox=self.outbox,
            sessions=self.sessions,
        )
        self.social = SocialService(
            events=self.events,
            sessions=self.sessions,
            registrations=self.registrations,
            engagement=self.engagement,
            unlist=self.review,
            outbox=self.outbox,
            audit=self.audit,
        )
        self.submit_registration()
        self.alice_actor = self.actor_for(self.alice)

    def check_in_alice(self) -> None:
        registration = self.registrations.find_active(
            self.session.id, self.alice.id
        )
        registration.check_in_now(self.inspector.id, CheckInMethod.SCAN, NOW)
        self.registrations.save(registration)

    def test_evaluation_requires_check_in(self) -> None:
        with self.assertRaises(PermissionDenied):
            self.social.evaluate(
                self.event.id, self.session.id, 5, "很好", self.alice_actor, NOW
            )

    def test_checked_in_participant_can_evaluate_once(self) -> None:
        self.check_in_alice()

        evaluation = self.social.evaluate(
            self.event.id, self.session.id, 5, "很好", self.alice_actor, NOW
        )

        self.assertEqual(evaluation.rating, 5)
        self.assertEqual(
            self.social.average_rating(self.event.id), Decimal("5.00")
        )
        with self.assertRaises(ConflictError):
            self.social.evaluate(
                self.event.id, self.session.id, 4, "再评", self.alice_actor, NOW
            )

    def test_rating_out_of_range_is_rejected(self) -> None:
        self.check_in_alice()

        with self.assertRaises(ValidationError):
            self.social.evaluate(
                self.event.id, self.session.id, 6, "超范围", self.alice_actor, NOW
            )

    def test_favorite_toggle(self) -> None:
        self.social.favorite(self.event.id, self.alice_actor, NOW)
        self.assertTrue(self.social.is_favorite(self.event.id, self.alice_actor))

        self.social.unfavorite(self.event.id, self.alice_actor)
        self.assertFalse(self.social.is_favorite(self.event.id, self.alice_actor))

    def test_report_and_dismiss(self) -> None:
        report = self.social.report(
            self.event.id, "信息不实", self.alice_actor, NOW
        )

        handled = self.social.handle_report(
            report.id,
            ReportDecision.DISMISS,
            "证据不足",
            self.admin_actor,
            NOW,
        )

        self.assertEqual(handled.status, ReportStatus.DISMISSED)
        self.assertIn(
            "ReportResolved",
            [event.event_type for event in self.outbox.events],
        )
        self.assertEqual(
            [item.id for item in self.social.list_my_reports(self.alice_actor)],
            [report.id],
        )

    def test_report_unlist_delists_event(self) -> None:
        report = self.social.report(
            self.event.id, "违规内容", self.alice_actor, NOW
        )

        handled = self.social.handle_report(
            report.id,
            ReportDecision.UNLIST,
            "确认违规",
            self.admin_actor,
            NOW,
        )

        self.assertEqual(handled.status, ReportStatus.UNLISTED)
        self.assertEqual(
            self.events.get(self.event.id).visibility, Visibility.DELISTED
        )

    def test_report_requires_participant(self) -> None:
        with self.assertRaises(PermissionDenied):
            self.social.report(
                self.event.id, "举报", self.organizer_actor, NOW
            )

    def test_handle_requires_admin(self) -> None:
        report = self.social.report(
            self.event.id, "举报", self.alice_actor, NOW
        )

        with self.assertRaises(PermissionDenied):
            self.social.handle_report(
                report.id,
                ReportDecision.DISMISS,
                "无",
                self.alice_actor,
                NOW,
            )

    def test_pending_reports_list_is_admin_only(self) -> None:
        self.social.report(self.event.id, "举报", self.alice_actor, NOW)

        page = self.social.list_pending_reports(self.admin_actor, PageRequest())
        self.assertEqual(page.total, 1)

        with self.assertRaises(PermissionDenied):
            self.social.list_pending_reports(self.alice_actor, PageRequest())


if __name__ == "__main__":
    unittest.main()
