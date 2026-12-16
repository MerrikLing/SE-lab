import unittest
from datetime import timedelta
from decimal import Decimal

from ticketing.adapters.sqlite.event_repo import (
    SqliteEventRepository,
    SqliteEventSessionRepository,
)
from ticketing.adapters.sqlite.event_search import SqliteEventSearchReadPort
from ticketing.catalog.dto import CreateEventCommand, SessionDraft, TicketTypeDraft
from ticketing.catalog.policies import SortPlan
from ticketing.catalog.services import (
    EventAuthoringService,
    EventQueryService,
    EventReviewService,
)
from ticketing.shared.dto import EventSearchCriteria, PageRequest, SortSpec
from ticketing.shared.errors import NotFoundError
from ticketing.shared.types import Role

from tests.support import NOW, RecordingOutbox, ServiceTestCase


class EventQueryServiceTest(ServiceTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.events = SqliteEventRepository(self.uow.conn)
        self.sessions = SqliteEventSessionRepository(self.uow.conn)
        self.search = SqliteEventSearchReadPort(self.uow.conn)
        self.authoring = EventAuthoringService(
            events=self.events, sessions=self.sessions, audit=self.audit
        )
        self.review = EventReviewService(
            events=self.events,
            audit=self.audit,
            outbox=RecordingOutbox(),
            sessions=self.sessions,
        )
        self.query = EventQueryService(events=self.events, search=self.search)
        self.organizer = self.make_user("org", Role.ORGANIZER)
        self.actor = self.actor_for(self.organizer)
        self.other_org = self.make_user("other", Role.ORGANIZER)
        self.other_actor = self.actor_for(self.other_org)
        self.admin = self.make_user("admin", Role.ADMIN)
        self.admin_actor = self.actor_for(self.admin)

    def create_event(
        self,
        title: str = "城市音乐会",
        location: str = "中心广场",
        price: str = "10.00",
        start_hours: int = 2,
        organizer_actor=None,
        publish: bool = True,
        submit: bool = True,
    ):
        actor = organizer_actor or self.actor
        command = CreateEventCommand(
            title=title,
            category="音乐",
            location=location,
            description="简介",
            cover_url=None,
            sale_start_at=NOW - timedelta(hours=1),
            registration_deadline=NOW + timedelta(hours=1),
            sessions=(
                SessionDraft(
                    start_at=NOW + timedelta(hours=start_hours),
                    end_at=NOW + timedelta(hours=start_hours + 2),
                    location=location,
                    capacity=10,
                    ticket_types=(
                        TicketTypeDraft(
                            name="普通票", price=Decimal(price), quota=10
                        ),
                    ),
                ),
            ),
            now=NOW,
        )
        event = self.authoring.create_draft(command, actor)
        if submit:
            self.authoring.submit_for_review(event.id, actor, NOW)
        if publish:
            self.review.approve(event.id, "通过", self.admin_actor, NOW)
        return self.events.get(event.id)

    def titles(self, criteria: EventSearchCriteria) -> list[str]:
        return [card.title for card in self.query.search(criteria).items]

    def test_search_only_returns_listed_published_or_ended(self) -> None:
        self.create_event(title="已发布")
        ended = self.create_event(title="已结束")
        ended.finish(NOW)
        self.events.save(ended)
        self.create_event(title="待审核", publish=False)
        self.create_event(title="草稿", submit=False, publish=False)
        rejected = self.create_event(title="被退回", publish=False)
        rejected.reject(self.admin.id, "不行", NOW)
        self.events.save(rejected)
        cancelled = self.create_event(title="已取消", publish=False)
        cancelled.cancel(NOW)
        self.events.save(cancelled)
        delisted = self.create_event(title="已下架")
        delisted.unlist("违规", self.admin.id, NOW)
        self.events.save(delisted)

        self.assertEqual(
            sorted(self.titles(EventSearchCriteria())), sorted(["已发布", "已结束"])
        )

    def test_filters_combine_with_and(self) -> None:
        self.create_event(title="城市音乐会", location="中心广场", price="10.00")
        self.create_event(
            title="社区市集",
            location="东门",
            price="20.00",
            start_hours=3,
            organizer_actor=self.other_actor,
        )

        criteria = EventSearchCriteria(
            location="中心", min_price=Decimal("5"), max_price=Decimal("15")
        )
        self.assertEqual(self.titles(criteria), ["城市音乐会"])

        criteria = EventSearchCriteria(keyword="市集")
        self.assertEqual(self.titles(criteria), ["社区市集"])

        criteria = EventSearchCriteria(keyword="Other")
        self.assertEqual(self.titles(criteria), ["社区市集"])

        criteria = EventSearchCriteria(start_from=NOW + timedelta(hours=2, minutes=30))
        self.assertEqual(self.titles(criteria), ["社区市集"])

    def test_secondary_sort_applies_when_primary_ties(self) -> None:
        self.create_event(title="便宜", price="10.00", start_hours=2)
        self.create_event(title="昂贵", price="30.00", start_hours=2)

        criteria = EventSearchCriteria(
            sorts=(SortSpec("start_at"), SortSpec("price", descending=True))
        )
        self.assertEqual(self.titles(criteria), ["昂贵", "便宜"])

    def test_pagination_and_out_of_range(self) -> None:
        for index in range(3):
            self.create_event(title=f"活动{index}", start_hours=2 + index)

        first = self.query.search(
            EventSearchCriteria(page=PageRequest(page=1, size=2))
        )
        self.assertEqual((len(first.items), first.total), (2, 3))

        second = self.query.search(
            EventSearchCriteria(page=PageRequest(page=2, size=2))
        )
        self.assertEqual(len(second.items), 1)

        empty = self.query.search(
            EventSearchCriteria(page=PageRequest(page=3, size=2))
        )
        self.assertEqual(empty.items, [])

    def test_detail_contains_sessions_and_remaining(self) -> None:
        event = self.create_event()

        detail = self.query.get_detail(event.id, None)

        self.assertEqual(detail.title, "城市音乐会")
        self.assertEqual(len(detail.sessions), 1)
        self.assertEqual(detail.sessions[0].remaining, 10)
        self.assertEqual(detail.sessions[0].ticket_types[0].remaining, 10)

    def test_draft_detail_is_hidden_from_public_but_visible_to_owner_and_admin(
        self,
    ) -> None:
        draft = self.create_event(title="草稿", submit=False, publish=False)

        with self.assertRaises(NotFoundError):
            self.query.get_detail(draft.id, None)
        self.assertIsNotNone(self.query.get_detail(draft.id, self.actor))
        self.assertIsNotNone(self.query.get_detail(draft.id, self.admin_actor))


class SortPlanTest(unittest.TestCase):
    def test_whitelists_and_caps_sort_keys(self) -> None:
        specs = SortPlan().normalize(
            [
                ("start_at", False),
                ("unknown", False),
                ("price", True),
                ("published_at", False),
                ("location", False),
            ]
        )
        self.assertEqual(
            [(spec.field, spec.descending) for spec in specs],
            [("start_at", False), ("price", True), ("published_at", False)],
        )

    def test_only_invalid_fields_yields_empty(self) -> None:
        self.assertEqual(SortPlan().normalize([("hack", False)]), ())


if __name__ == "__main__":
    unittest.main()
