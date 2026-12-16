import unittest
from datetime import timedelta
from decimal import Decimal

from ticketing.adapters.sqlite.event_repo import (
    SqliteEventRepository,
    SqliteEventSessionRepository,
)
from ticketing.adapters.sqlite.seat_inventory import SqliteSeatInventory
from ticketing.catalog.dto import (
    CreateEventCommand,
    SessionDraft,
    TicketTypeDraft,
    UpdateSessionCommand,
    UpdateTicketTypeCommand,
)
from ticketing.catalog.services import EventAuthoringService, SessionManagementService
from ticketing.shared.errors import IllegalTransition, PermissionDenied, ValidationError
from ticketing.shared.types import EventStatus, Role

from tests.support import NOW, ServiceTestCase


def session_draft(capacity: int = 10, location: str = "中心广场") -> SessionDraft:
    return SessionDraft(
        start_at=NOW + timedelta(hours=2),
        end_at=NOW + timedelta(hours=4),
        location=location,
        capacity=capacity,
        ticket_types=(
            TicketTypeDraft(name="普通票", price=Decimal("10.00"), quota=capacity),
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


class PromotionSpy:
    def __init__(self) -> None:
        self.calls = []

    def promote_available(self, session_id, now) -> int:
        self.calls.append((session_id, now))
        return 0


class SessionManagementServiceTest(ServiceTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.events = SqliteEventRepository(self.uow.conn)
        self.sessions = SqliteEventSessionRepository(self.uow.conn)
        self.seats = SqliteSeatInventory(self.uow.conn)
        self.authoring = EventAuthoringService(
            events=self.events, sessions=self.sessions, audit=self.audit
        )
        self.promotion = PromotionSpy()
        self.service = SessionManagementService(
            events=self.events,
            sessions=self.sessions,
            seats=self.seats,
            users=self.users,
            access=self.access,
            audit=self.audit,
            promotion=self.promotion,
        )
        self.organizer = self.make_user("org", Role.ORGANIZER)
        self.actor = self.actor_for(self.organizer)
        self.admin = self.make_user("admin", Role.ADMIN)
        self.inspector = self.make_user("inspector", Role.INSPECTOR)
        self.participant = self.make_user("alice")

        self.event = self.authoring.create_draft(create_command(), self.actor)
        self.session = self.sessions.list_by_event(self.event.id)[0]

    def publish(self) -> None:
        self.authoring.submit_for_review(self.event.id, self.actor, NOW)
        stored = self.events.get(self.event.id)
        stored.approve(self.admin.id, None, NOW)
        self.events.save(stored)

    def set_booked(self, count: int) -> None:
        self.uow.conn.execute(
            "UPDATE event_session SET booked_count = ? WHERE id = ?",
            (count, str(self.session.id)),
        )

    def test_add_session_returns_published_event_to_review(self) -> None:
        self.publish()

        added = self.service.add_session(
            self.event.id, session_draft(capacity=8, location="二号厅"), self.actor, NOW
        )

        self.assertEqual(self.events.get(self.event.id).status, EventStatus.PENDING_REVIEW)
        self.assertEqual(len(self.sessions.list_by_event(self.event.id)), 2)
        self.assertEqual(self.sessions.get(added.id).ticket_types[0].quota, 8)

    def test_update_session_metadata_preserves_booked_count(self) -> None:
        self.set_booked(5)

        updated = self.service.update_session(
            self.session.id,
            UpdateSessionCommand(location="新厅"),
            self.actor,
            NOW,
        )

        stored = self.sessions.get(updated.id)
        self.assertEqual(stored.location, "新厅")
        self.assertEqual(stored.booked_count, 5)

    def test_capacity_below_booked_is_rejected(self) -> None:
        self.set_booked(5)

        with self.assertRaises(ValidationError):
            self.service.update_session(
                self.session.id,
                UpdateSessionCommand(capacity=3),
                self.actor,
                NOW,
            )

    def test_update_session_time_location_returns_published_to_review(self) -> None:
        self.publish()

        self.service.update_session(
            self.session.id,
            UpdateSessionCommand(
                start_at=NOW + timedelta(hours=5),
                end_at=NOW + timedelta(hours=7),
                location="新厅",
            ),
            self.actor,
            NOW,
        )

        self.assertEqual(
            self.events.get(self.event.id).status, EventStatus.PENDING_REVIEW
        )

    def test_capacity_increase_triggers_promotion(self) -> None:
        self.service.update_session(
            self.session.id,
            UpdateSessionCommand(capacity=12),
            self.actor,
            NOW,
        )

        self.assertEqual(self.promotion.calls[0][0], self.session.id)

    def test_update_ticket_price_returns_published_event_to_review(self) -> None:
        self.publish()
        ticket = self.sessions.get(self.session.id).ticket_types[0]

        self.service.update_ticket_type(
            self.session.id,
            ticket.id,
            UpdateTicketTypeCommand(price=Decimal("20.00")),
            self.actor,
            NOW,
        )

        self.assertEqual(self.events.get(self.event.id).status, EventStatus.PENDING_REVIEW)

    def test_update_ticket_type_rejects_non_finite_price(self) -> None:
        ticket = self.sessions.get(self.session.id).ticket_types[0]
        for raw in ("NaN", "sNaN", "Infinity"):
            with self.subTest(raw=raw):
                with self.assertRaises(ValidationError):
                    self.service.update_ticket_type(
                        self.session.id,
                        ticket.id,
                        UpdateTicketTypeCommand(price=Decimal(raw)),
                        self.actor,
                        NOW,
                    )

    def test_non_boundary_session_time_change_returns_published_to_review(self) -> None:
        two_sessions = CreateEventCommand(
            title="多场次活动",
            category="音乐",
            location="中心广场",
            description="两场演出",
            cover_url=None,
            sale_start_at=NOW - timedelta(hours=1),
            registration_deadline=NOW + timedelta(hours=1),
            sessions=(
                session_draft(),
                SessionDraft(
                    start_at=NOW + timedelta(hours=6),
                    end_at=NOW + timedelta(hours=8),
                    location="中心广场",
                    capacity=10,
                    ticket_types=(
                        TicketTypeDraft(
                            name="普通票", price=Decimal("10.00"), quota=10
                        ),
                    ),
                ),
            ),
            now=NOW,
        )
        event = self.authoring.create_draft(two_sessions, self.actor)
        self.authoring.submit_for_review(event.id, self.actor, NOW)
        stored = self.events.get(event.id)
        stored.approve(self.admin.id, None, NOW)
        self.events.save(stored)
        sessions = sorted(
            self.sessions.list_by_event(event.id), key=lambda s: s.start_at
        )
        first = sessions[0]

        self.service.update_session(
            first.id,
            UpdateSessionCommand(
                end_at=NOW + timedelta(hours=3, minutes=30)
            ),
            self.actor,
            NOW,
        )

        self.assertEqual(
            self.events.get(event.id).status, EventStatus.PENDING_REVIEW
        )

    def test_structural_edit_rejected_on_terminal_events(self) -> None:
        self.publish()
        ended = self.events.get(self.event.id)
        ended.finish(NOW)
        self.events.save(ended)
        with self.assertRaises(IllegalTransition):
            self.service.update_session(
                self.session.id,
                UpdateSessionCommand(location="新厅"),
                self.actor,
                NOW,
            )

        cancelled = self.authoring.create_draft(create_command(), self.actor)
        stored = self.events.get(cancelled.id)
        stored.cancel(NOW)
        self.events.save(stored)
        with self.assertRaises(IllegalTransition):
            self.service.add_session(
                cancelled.id, session_draft(), self.actor, NOW
            )

    def test_increasing_quota_triggers_promotion(self) -> None:
        ticket = self.sessions.get(self.session.id).ticket_types[0]

        self.service.update_ticket_type(
            self.session.id,
            ticket.id,
            UpdateTicketTypeCommand(quota=20),
            self.actor,
            NOW,
        )

        self.assertEqual(self.promotion.calls[0][0], self.session.id)

    def test_remove_session_with_bookings_is_rejected(self) -> None:
        self.set_booked(1)

        with self.assertRaises(ValidationError):
            self.service.remove_session(self.session.id, self.actor, NOW)

    def test_remove_empty_session(self) -> None:
        self.service.remove_session(self.session.id, self.actor, NOW)
        self.assertEqual(self.sessions.list_by_event(self.event.id), [])

    def test_remove_sold_ticket_type_is_rejected(self) -> None:
        ticket = self.sessions.get(self.session.id).ticket_types[0]
        self.uow.conn.execute(
            "UPDATE ticket_type SET sold_count = 1 WHERE id = ?", (str(ticket.id),)
        )

        with self.assertRaises(ValidationError):
            self.service.remove_ticket_type(
                self.session.id, ticket.id, self.actor, NOW
            )

    def _insert_cancelled_history(self) -> None:
        ticket = self.sessions.get(self.session.id).ticket_types[0]
        self.uow.conn.execute(
            """
            INSERT INTO registration
              (id, event_id, session_id, ticket_type_id, participant_id,
               purchaser_id, status, waitlist_no, seat_no, payment_status,
               payment_ref, qr_nonce, created_at, updated_at, version)
            VALUES ('r-history', ?, ?, ?, ?, ?, 'cancelled', NULL, 1, 'paid',
                    'sim:r-history', 'n-history', ?, ?, 0)
            """,
            (
                str(self.event.id),
                str(self.session.id),
                str(ticket.id),
                str(self.participant.id),
                str(self.participant.id),
                NOW.isoformat(),
                NOW.isoformat(),
            ),
        )

    def test_remove_session_with_registration_history_is_rejected(self) -> None:
        self._insert_cancelled_history()

        with self.assertRaises(ValidationError):
            self.service.remove_session(self.session.id, self.actor, NOW)

    def test_remove_ticket_type_with_history_is_rejected(self) -> None:
        self._insert_cancelled_history()
        ticket = self.sessions.get(self.session.id).ticket_types[0]

        with self.assertRaises(ValidationError):
            self.service.remove_ticket_type(
                self.session.id, ticket.id, self.actor, NOW
            )

    def test_assign_and_revoke_inspector(self) -> None:
        self.service.assign_inspector(
            self.session.id, self.inspector.id, self.actor, NOW
        )
        self.assertTrue(self.access.is_assigned(self.session.id, self.inspector.id))

        self.service.revoke_inspector(
            self.session.id, self.inspector.id, self.actor, NOW
        )
        self.assertFalse(self.access.is_assigned(self.session.id, self.inspector.id))

    def test_assign_requires_event_owner(self) -> None:
        other = self.make_user("other", Role.ORGANIZER)

        with self.assertRaises(PermissionDenied):
            self.service.assign_inspector(
                self.session.id, self.inspector.id, self.actor_for(other), NOW
            )

    def test_assign_requires_inspector_role(self) -> None:
        with self.assertRaises(ValidationError):
            self.service.assign_inspector(
                self.session.id, self.participant.id, self.actor, NOW
            )


if __name__ == "__main__":
    unittest.main()
