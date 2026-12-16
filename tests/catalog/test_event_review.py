import unittest
from datetime import timedelta
from decimal import Decimal

from ticketing.adapters.sqlite.event_repo import (
    SqliteEventRepository,
    SqliteEventSessionRepository,
)
from ticketing.catalog.dto import CreateEventCommand, SessionDraft, TicketTypeDraft
from ticketing.catalog.services import EventAuthoringService, EventReviewService
from ticketing.shared.dto import PageRequest
from ticketing.shared.errors import IllegalTransition, PermissionDenied, ValidationError
from ticketing.shared.types import EventStatus, Role, Visibility

from tests.support import NOW, RecordingOutbox, ServiceTestCase


def session_draft() -> SessionDraft:
    return SessionDraft(
        start_at=NOW + timedelta(hours=2),
        end_at=NOW + timedelta(hours=4),
        location="中心广场",
        capacity=10,
        ticket_types=(
            TicketTypeDraft(name="普通票", price=Decimal("10.00"), quota=10),
        ),
    )


def create_command() -> CreateEventCommand:
    return CreateEventCommand(
        title="城市音乐会",
        category="音乐",
        location="中心广场",
        description="一场露天音乐会",
        cover_url=None,
        sale_start_at=NOW - timedelta(hours=1),
        registration_deadline=NOW + timedelta(hours=1),
        sessions=(session_draft(),),
        now=NOW,
    )


class EventReviewServiceTest(ServiceTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.events = SqliteEventRepository(self.uow.conn)
        self.sessions = SqliteEventSessionRepository(self.uow.conn)
        self.outbox = RecordingOutbox()
        self.authoring = EventAuthoringService(
            events=self.events, sessions=self.sessions, audit=self.audit
        )
        self.service = EventReviewService(
            events=self.events,
            audit=self.audit,
            outbox=self.outbox,
            sessions=self.sessions,
        )
        self.organizer = self.make_user("org", Role.ORGANIZER)
        self.actor = self.actor_for(self.organizer)
        self.admin = self.make_user("admin", Role.ADMIN)
        self.admin_actor = self.actor_for(self.admin)

    def pending_event(self):
        event = self.authoring.create_draft(create_command(), self.actor)
        return self.authoring.submit_for_review(event.id, self.actor, NOW)

    def approved_event(self):
        event = self.pending_event()
        return self.service.approve(event.id, "通过", self.admin_actor, NOW)

    def test_list_pending_requires_admin(self) -> None:
        self.pending_event()

        page = self.service.list_pending(self.admin_actor, PageRequest())
        self.assertEqual(page.total, 1)

        with self.assertRaises(PermissionDenied):
            self.service.list_pending(self.actor, PageRequest())

    def test_approve_publishes_and_enqueues_review_result(self) -> None:
        event = self.pending_event()

        approved = self.service.approve(event.id, "通过", self.admin_actor, NOW)

        self.assertEqual(approved.status, EventStatus.PUBLISHED)
        self.assertEqual(approved.published_at, NOW)
        self.assertEqual(len(self.outbox.events), 1)
        message = self.outbox.events[0]
        self.assertEqual(message.event_type, "ReviewDecided")
        self.assertEqual(message.payload["approved"], "true")
        self.assertEqual(message.payload["organizer_id"], str(self.organizer.id))

    def test_reject_requires_reason(self) -> None:
        event = self.pending_event()

        with self.assertRaises(ValidationError):
            self.service.reject(event.id, "  ", self.admin_actor, NOW)

    def test_reject_moves_to_review_rejected(self) -> None:
        event = self.pending_event()

        rejected = self.service.reject(
            event.id, "信息不完整", self.admin_actor, NOW
        )

        self.assertEqual(rejected.status, EventStatus.REVIEW_REJECTED)
        self.assertEqual(self.outbox.events[0].payload["approved"], "false")

    def test_approve_non_pending_is_rejected(self) -> None:
        event = self.pending_event()
        self.service.approve(event.id, "通过", self.admin_actor, NOW)

        with self.assertRaises(IllegalTransition):
            self.service.approve(event.id, "再次通过", self.admin_actor, NOW)

    def test_non_admin_cannot_review(self) -> None:
        event = self.pending_event()

        with self.assertRaises(PermissionDenied):
            self.service.approve(event.id, "通过", self.actor, NOW)

    def test_unlist_keeps_status_and_relist_restores(self) -> None:
        event = self.approved_event()

        self.service.unlist(event.id, "违规", self.admin_actor, NOW)
        unlisted = self.events.get(event.id)
        self.assertEqual(unlisted.status, EventStatus.PUBLISHED)
        self.assertEqual(unlisted.visibility, Visibility.DELISTED)

        self.service.relist(event.id, self.admin_actor, NOW)
        self.assertEqual(self.events.get(event.id).visibility, Visibility.LISTED)

    def test_approve_revalidates_publishability(self) -> None:
        event = self.pending_event()
        stored = self.events.get(event.id)
        stored.title = "   "
        self.events.save(stored)

        with self.assertRaises(ValidationError):
            self.service.approve(event.id, "通过", self.admin_actor, NOW)

        self.assertEqual(
            self.events.get(event.id).status, EventStatus.PENDING_REVIEW
        )


if __name__ == "__main__":
    unittest.main()
