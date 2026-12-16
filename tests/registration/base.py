"""报名测试基座：真实仓储 + 已发布活动 + 代报入口。"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from ticketing.adapters.sqlite.event_repo import (
    SqliteEventRepository,
    SqliteEventSessionRepository,
)
from ticketing.adapters.sqlite.idempotency_store import SqliteIdempotencyStore
from ticketing.adapters.sqlite.registration_repo import SqliteRegistrationRepository
from ticketing.adapters.sqlite.seat_inventory import SqliteSeatInventory
from ticketing.catalog.dto import CreateEventCommand, SessionDraft, TicketTypeDraft
from ticketing.catalog.services import EventAuthoringService, EventReviewService
from ticketing.registration.dto import RegisterCommand
from ticketing.registration.services import RegistrationService
from ticketing.shared.types import Role

from tests.support import NOW, RecordingOutbox, ServiceTestCase


class FakeQrCodec:
    def __init__(self) -> None:
        self.tokens: list = []

    def sign(self, token) -> str:
        self.tokens.append(token)
        return f"qr:{token.nonce}"

    def verify(self, raw, now):
        raise NotImplementedError


class RegistrationTestBase(ServiceTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.events = SqliteEventRepository(self.uow.conn)
        self.sessions = SqliteEventSessionRepository(self.uow.conn)
        self.seats = SqliteSeatInventory(self.uow.conn)
        self.registrations = SqliteRegistrationRepository(self.uow.conn)
        self.idempotency = SqliteIdempotencyStore(self.uow.conn)
        self.outbox = RecordingOutbox()
        self.qr_codec = FakeQrCodec()
        self.authoring = EventAuthoringService(
            events=self.events, sessions=self.sessions, audit=self.audit
        )
        self.review = EventReviewService(
            events=self.events,
            audit=self.audit,
            outbox=self.outbox,
            sessions=self.sessions,
        )
        self.service = RegistrationService(
            events=self.events,
            sessions=self.sessions,
            registrations=self.registrations,
            seats=self.seats,
            idempotency=self.idempotency,
            access=self.access,
            users=self.users,
            outbox=self.outbox,
            audit=self.audit,
            qr_codec=self.qr_codec,
        )
        self.organizer = self.make_user("org", Role.ORGANIZER)
        self.organizer_actor = self.actor_for(self.organizer)
        self.admin = self.make_user("admin", Role.ADMIN)
        self.admin_actor = self.actor_for(self.admin)
        self.alice = self.make_user("alice")
        self.bob = self.make_user("bob")
        self.carol = self.make_user("carol")
        self.dave = self.make_user("dave")
        self.create_event()

    def create_event(self, capacity: int = 10, quota: int | None = None):
        command = CreateEventCommand(
            title="城市音乐会",
            category="音乐",
            location="中心广场",
            description="简介",
            cover_url=None,
            sale_start_at=NOW - timedelta(hours=1),
            registration_deadline=NOW + timedelta(hours=1),
            sessions=(
                SessionDraft(
                    start_at=NOW + timedelta(hours=2),
                    end_at=NOW + timedelta(hours=4),
                    location="中心广场",
                    capacity=capacity,
                    ticket_types=(
                        TicketTypeDraft(
                            name="普通票",
                            price=Decimal("10.00"),
                            quota=quota if quota is not None else capacity,
                        ),
                    ),
                ),
            ),
            now=NOW,
        )
        event = self.authoring.create_draft(command, self.organizer_actor)
        self.authoring.submit_for_review(event.id, self.organizer_actor, NOW)
        self.review.approve(event.id, "通过", self.admin_actor, NOW)
        self.event = self.events.get(event.id)
        self.session = self.sessions.list_by_event(event.id)[0]
        self.outbox.events.clear()
        return self.event, self.session

    def submit_registration(
        self,
        beneficiaries: tuple[str, ...] = ("alice",),
        key: str = "key-1",
        purchaser: str | None = None,
        now=NOW,
    ):
        purchaser_user = self.users.find_user_by_account(purchaser or beneficiaries[0])
        beneficiary_ids = tuple(
            self.users.find_user_by_account(name).id for name in beneficiaries
        )
        return self.service.register(
            RegisterCommand(
                event_id=self.event.id,
                session_id=self.session.id,
                ticket_type_id=self.session.ticket_types[0].id,
                beneficiaries=beneficiary_ids,
                request_id=key,
                now=now,
            ),
            self.actor_for(purchaser_user),
        )
