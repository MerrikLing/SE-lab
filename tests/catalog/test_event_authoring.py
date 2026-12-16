import unittest
from datetime import timedelta
from decimal import Decimal

from ticketing.adapters.sqlite.event_repo import (
    SqliteEventRepository,
    SqliteEventSessionRepository,
)
from ticketing.catalog.domain import EventPatch
from ticketing.catalog.dto import CreateEventCommand, SessionDraft, TicketTypeDraft
from ticketing.catalog.services import EventAuthoringService
from ticketing.shared.errors import PermissionDenied, ValidationError
from ticketing.shared.types import EventStatus, Role, Visibility

from tests.support import NOW, ServiceTestCase


def session_draft(
    capacity: int = 10, price: str = "10.00", location: str = "中心广场"
) -> SessionDraft:
    return SessionDraft(
        start_at=NOW + timedelta(hours=2),
        end_at=NOW + timedelta(hours=4),
        location=location,
        capacity=capacity,
        ticket_types=(
            TicketTypeDraft(name="普通票", price=Decimal(price), quota=capacity),
        ),
    )


def create_command(sessions: tuple[SessionDraft, ...] | None = None) -> CreateEventCommand:
    return CreateEventCommand(
        title="城市音乐会",
        category="音乐",
        location="中心广场",
        description="一场露天音乐会",
        cover_url=None,
        sale_start_at=NOW - timedelta(hours=1),
        registration_deadline=NOW + timedelta(hours=1),
        sessions=sessions if sessions is not None else (session_draft(),),
        now=NOW,
    )


class EventAuthoringServiceTest(ServiceTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.events = SqliteEventRepository(self.uow.conn)
        self.sessions = SqliteEventSessionRepository(self.uow.conn)
        self.service = EventAuthoringService(
            events=self.events,
            sessions=self.sessions,
            audit=self.audit,
        )
        self.organizer = self.make_user("org", Role.ORGANIZER)
        self.actor = self.actor_for(self.organizer)
        self.admin = self.make_user("admin", Role.ADMIN)

    def create(self, sessions: tuple[SessionDraft, ...] | None = None):
        return self.service.create_draft(create_command(sessions), self.actor)

    def publish(self, event) -> None:
        self.service.submit_for_review(event.id, self.actor, NOW)
        stored = self.events.get(event.id)
        stored.approve(self.admin.id, None, NOW)
        self.events.save(stored)

    def test_create_draft_persists_sessions_and_derived_fields(self) -> None:
        event = self.create()

        self.assertEqual(event.status, EventStatus.DRAFT)
        self.assertEqual(event.visibility, Visibility.LISTED)
        stored = self.events.get(event.id)
        self.assertEqual(stored.start_at, NOW + timedelta(hours=2))
        self.assertEqual(stored.min_price, Decimal("10.00"))

        sessions = self.sessions.list_by_event(event.id)
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0].ticket_types[0].price, Decimal("10.00"))

    def test_participant_cannot_create_event(self) -> None:
        participant = self.make_user("alice")
        with self.assertRaises(PermissionDenied):
            self.service.create_draft(
                create_command(), self.actor_for(participant)
            )

    def test_cosmetic_edit_keeps_published_status(self) -> None:
        event = self.create()
        self.publish(event)

        updated = self.service.update_event(
            event.id, EventPatch(title="新标题"), self.actor, NOW
        )

        self.assertEqual(updated.status, EventStatus.PUBLISHED)
        self.assertEqual(updated.title, "新标题")

    def test_structural_edit_returns_published_event_to_review(self) -> None:
        event = self.create()
        self.publish(event)

        updated = self.service.update_event(
            event.id, EventPatch(location="新地点"), self.actor, NOW
        )

        self.assertEqual(updated.status, EventStatus.PENDING_REVIEW)
        self.assertEqual(updated.revision, 2)

    def test_other_organizer_cannot_edit(self) -> None:
        event = self.create()
        other = self.make_user("other", Role.ORGANIZER)

        with self.assertRaises(PermissionDenied):
            self.service.update_event(
                event.id, EventPatch(title="抢改"), self.actor_for(other), NOW
            )

    def test_submit_requires_publishable_event(self) -> None:
        event = self.create(sessions=())

        with self.assertRaises(ValidationError):
            self.service.submit_for_review(event.id, self.actor, NOW)

    def test_submit_moves_to_pending_review_and_bumps_revision(self) -> None:
        event = self.create()

        submitted = self.service.submit_for_review(event.id, self.actor, NOW)

        self.assertEqual(submitted.status, EventStatus.PENDING_REVIEW)
        self.assertEqual(submitted.revision, 1)

    def test_submit_requires_owner(self) -> None:
        event = self.create()
        other = self.make_user("other", Role.ORGANIZER)

        with self.assertRaises(PermissionDenied):
            self.service.submit_for_review(
                event.id, self.actor_for(other), NOW
            )

    def test_create_rejects_non_finite_price(self) -> None:
        for raw in ("NaN", "sNaN", "Infinity", "-Infinity"):
            with self.subTest(raw=raw):
                with self.assertRaises(ValidationError):
                    self.service.create_draft(
                        create_command(sessions=(session_draft(price=raw),)),
                        self.actor,
                    )


if __name__ == "__main__":
    unittest.main()
