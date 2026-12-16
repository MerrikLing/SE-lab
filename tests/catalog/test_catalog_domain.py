import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from ticketing.catalog.domain import (
    Event,
    EventPatch,
    EventSession,
    EventSnapshot,
    TicketType,
)
from ticketing.catalog.policies import EditReviewPolicy, ensure_publishable
from ticketing.shared.errors import IllegalTransition, SessionClosed, ValidationError
from ticketing.shared.types import (
    EventId,
    EventSessionId,
    EventStatus,
    TicketTypeId,
    UserId,
    Visibility,
)

NOW = datetime(2026, 1, 10, 12, 0, tzinfo=timezone.utc)


def make_event(status: EventStatus = EventStatus.PUBLISHED, **overrides) -> Event:
    values = dict(
        id=EventId("e1"),
        organizer_id=UserId("org1"),
        title="城市音乐会",
        category="音乐",
        location="中心广场",
        description="一场露天音乐会",
        cover_url=None,
        start_at=None,
        end_at=None,
        sale_start_at=NOW - timedelta(hours=1),
        registration_deadline=NOW + timedelta(hours=1),
        status=status,
        visibility=Visibility.LISTED,
        delisting_reason=None,
        review_note=None,
        reviewed_by=None,
        reviewed_at=None,
        min_price=None,
        published_at=NOW,
        created_at=NOW,
        updated_at=NOW,
        revision=1,
        version=0,
    )
    values.update(overrides)
    return Event(**values)


def make_ticket(
    session_id: EventSessionId = EventSessionId("s1"),
    price: str = "10.00",
    quota: int = 10,
    sold: int = 0,
) -> TicketType:
    return TicketType(
        id=TicketTypeId(f"t-{price}"),
        session_id=session_id,
        name="普通票",
        price=Decimal(price),
        quota=quota,
        sold_count=sold,
    )


def make_session(
    session_id: EventSessionId = EventSessionId("s1"),
    capacity: int = 10,
    booked: int = 0,
    start_at: datetime = NOW + timedelta(hours=2),
    end_at: datetime = NOW + timedelta(hours=4),
    tickets: list[TicketType] | None = None,
    settled_at: datetime | None = None,
) -> EventSession:
    return EventSession(
        id=session_id,
        event_id=EventId("e1"),
        start_at=start_at,
        end_at=end_at,
        location="中心广场",
        capacity=capacity,
        booked_count=booked,
        next_waitlist_no=0,
        settled_at=settled_at,
        ticket_types=tickets if tickets is not None else [make_ticket(session_id)],
        version=0,
    )


class EventLifecycleTest(unittest.TestCase):
    def test_draft_cannot_jump_to_published(self) -> None:
        event = make_event(status=EventStatus.DRAFT)
        with self.assertRaises(IllegalTransition):
            event.approve(UserId("admin"), None, NOW)

    def test_submit_reject_resubmit_approve(self) -> None:
        event = make_event(status=EventStatus.DRAFT)

        event.submit_for_review(NOW)
        self.assertEqual(event.status, EventStatus.PENDING_REVIEW)

        event.reject(UserId("admin"), "信息不完整", NOW)
        self.assertEqual(event.status, EventStatus.REVIEW_REJECTED)

        event.submit_for_review(NOW)
        self.assertEqual(event.status, EventStatus.PENDING_REVIEW)
        self.assertEqual(event.revision, 3)

        event.approve(UserId("admin"), "通过", NOW)
        self.assertEqual(event.status, EventStatus.PUBLISHED)
        self.assertEqual(event.published_at, NOW)

    def test_reject_requires_reason(self) -> None:
        event = make_event(status=EventStatus.PENDING_REVIEW)
        with self.assertRaises(ValidationError):
            event.reject(UserId("admin"), "  ", NOW)

    def test_structural_edit_withdraws_published_event_for_review(self) -> None:
        event = make_event(status=EventStatus.PUBLISHED)
        event.apply_edit(EventPatch(location="新地点"), NOW)
        event.withdraw_for_review(NOW)
        self.assertEqual(event.status, EventStatus.PENDING_REVIEW)
        self.assertEqual(event.revision, 2)

    def test_finish_only_from_published(self) -> None:
        event = make_event(status=EventStatus.PUBLISHED)
        event.finish(NOW)
        self.assertEqual(event.status, EventStatus.ENDED)
        with self.assertRaises(IllegalTransition):
            event.finish(NOW)


class EventRulesTest(unittest.TestCase):
    def test_registrable_only_in_sale_window_and_listed(self) -> None:
        event = make_event()
        event.assert_registrable(NOW)

        with self.assertRaises(ValidationError):
            make_event(visibility=Visibility.DELISTED).assert_registrable(NOW)
        with self.assertRaises(ValidationError):
            make_event(sale_start_at=NOW + timedelta(hours=1)).assert_registrable(NOW)
        with self.assertRaises(ValidationError):
            make_event(
                registration_deadline=NOW - timedelta(minutes=1)
            ).assert_registrable(NOW)
        with self.assertRaises(ValidationError):
            make_event(status=EventStatus.CANCELLED).assert_registrable(NOW)

    def test_cancellable_before_earliest_session(self) -> None:
        event = make_event()
        event.assert_cancellable(NOW, NOW + timedelta(hours=1))

        with self.assertRaises(IllegalTransition):
            event.assert_cancellable(NOW, NOW - timedelta(minutes=1))
        with self.assertRaises(IllegalTransition):
            make_event(status=EventStatus.ENDED).assert_cancellable(NOW, None)

    def test_unlist_keeps_status_and_is_reversible(self) -> None:
        event = make_event()
        event.unlist("违规", UserId("admin"), NOW)
        self.assertEqual(event.status, EventStatus.PUBLISHED)
        self.assertEqual(event.visibility, Visibility.DELISTED)
        self.assertFalse(event.is_visible_in_search())

        event.relist(UserId("admin"), NOW)
        self.assertEqual(event.visibility, Visibility.LISTED)
        self.assertTrue(event.is_visible_in_search())


class EventSessionTest(unittest.TestCase):
    def test_remaining_and_capacity_guard(self) -> None:
        session = make_session(capacity=10, booked=3)
        self.assertEqual(session.remaining_snapshot(), 7)
        session.assert_capacity_allows(3, 3)
        with self.assertRaises(ValidationError):
            session.assert_capacity_allows(2, 3)

    def test_accepting_until_session_end(self) -> None:
        session = make_session()
        session.assert_accepting(NOW)
        with self.assertRaises(SessionClosed):
            make_session(end_at=NOW - timedelta(minutes=1)).assert_accepting(NOW)
        with self.assertRaises(SessionClosed):
            make_session(settled_at=NOW).assert_accepting(NOW)

    def test_started_and_finished(self) -> None:
        session = make_session(
            start_at=NOW - timedelta(hours=1), end_at=NOW + timedelta(hours=1)
        )
        self.assertTrue(session.is_started(NOW))
        self.assertFalse(session.is_finished(NOW))
        self.assertTrue(session.is_finished(NOW + timedelta(hours=2)))


class DerivedFieldsTest(unittest.TestCase):
    def test_sync_derived_uses_earliest_latest_and_lowest_price(self) -> None:
        event = make_event(status=EventStatus.DRAFT)
        sessions = [
            make_session(
                EventSessionId("s1"),
                start_at=NOW + timedelta(hours=3),
                end_at=NOW + timedelta(hours=5),
                tickets=[make_ticket(EventSessionId("s1"), "30.00")],
            ),
            make_session(
                EventSessionId("s2"),
                start_at=NOW + timedelta(hours=2),
                end_at=NOW + timedelta(hours=6),
                tickets=[make_ticket(EventSessionId("s2"), "20.00")],
            ),
        ]

        event.sync_derived(sessions)

        self.assertEqual(event.start_at, NOW + timedelta(hours=2))
        self.assertEqual(event.end_at, NOW + timedelta(hours=6))
        self.assertEqual(event.min_price, Decimal("20.00"))

        event.sync_derived([])
        self.assertIsNone(event.start_at)
        self.assertIsNone(event.end_at)
        self.assertIsNone(event.min_price)


class EditReviewPolicyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.sessions = [make_session(tickets=[make_ticket(price="10.00")])]
        self.before = EventSnapshot.from_event(make_event(), self.sessions)

    def test_cosmetic_change_does_not_require_review(self) -> None:
        after = replace(self.before, title="新标题", description="新简介")
        self.assertFalse(EditReviewPolicy().classify(self.before, after))

    def test_price_change_requires_review(self) -> None:
        after = replace(self.before, ticket_prices=(Decimal("20.00"),))
        self.assertTrue(EditReviewPolicy().classify(self.before, after))

    def test_location_change_requires_review(self) -> None:
        after = replace(self.before, location="新地点")
        self.assertTrue(EditReviewPolicy().classify(self.before, after))


class PublishabilityTest(unittest.TestCase):
    def test_at_least_one_session_and_ticket(self) -> None:
        event = make_event(status=EventStatus.DRAFT)
        with self.assertRaises(ValidationError):
            ensure_publishable(event, [])
        with self.assertRaises(ValidationError):
            ensure_publishable(event, [make_session(tickets=[])])

    def test_valid_event_passes(self) -> None:
        event = make_event(status=EventStatus.DRAFT)
        ensure_publishable(event, [make_session()])

    def test_capacity_below_booked_is_rejected(self) -> None:
        event = make_event(status=EventStatus.DRAFT)
        with self.assertRaises(ValidationError):
            ensure_publishable(event, [make_session(capacity=2, booked=3)])


if __name__ == "__main__":
    unittest.main()
