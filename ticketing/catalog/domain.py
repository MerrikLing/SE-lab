"""活动、场次、票种与编辑快照。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Sequence

from ticketing.shared.errors import IllegalTransition, SessionClosed, ValidationError
from ticketing.shared.types import (
    EventId,
    EventSessionId,
    EventStatus,
    TicketTypeId,
    UserId,
    Visibility,
)

from .commands import EventPatch
from .policies import EventStateMachine


@dataclass
class TicketType:
    id: TicketTypeId
    session_id: EventSessionId
    name: str
    price: Decimal
    quota: int
    sold_count: int


@dataclass
class EventSession:
    id: EventSessionId
    event_id: EventId
    start_at: datetime
    end_at: datetime
    location: str
    capacity: int
    booked_count: int
    next_waitlist_no: int
    settled_at: datetime | None
    ticket_types: list[TicketType]
    version: int

    def remaining_snapshot(self) -> int:
        return self.capacity - self.booked_count

    def is_started(self, now: datetime) -> bool:
        return now >= self.start_at

    def is_finished(self, now: datetime) -> bool:
        return now > self.end_at

    def assert_capacity_allows(self, new_capacity: int, occupied: int) -> None:
        if new_capacity < 0:
            raise ValidationError("容量不能为负")
        if new_capacity < occupied:
            raise ValidationError("容量不得小于已报名数")

    def assert_accepting(self, now: datetime) -> None:
        if self.settled_at is not None or now > self.end_at:
            raise SessionClosed("场次已结束，不再接受报名")

    def find_ticket_type(self, ticket_type_id: TicketTypeId) -> TicketType | None:
        return next(
            (item for item in self.ticket_types if item.id == ticket_type_id), None
        )


@dataclass
class Event:
    id: EventId
    organizer_id: UserId
    title: str
    category: str
    location: str
    description: str
    cover_url: str | None
    start_at: datetime | None
    end_at: datetime | None
    sale_start_at: datetime
    registration_deadline: datetime
    status: EventStatus
    visibility: Visibility
    delisting_reason: str | None
    review_note: str | None
    reviewed_by: UserId | None
    reviewed_at: datetime | None
    min_price: Decimal | None
    published_at: datetime | None
    created_at: datetime
    updated_at: datetime
    revision: int
    version: int

    def submit_for_review(self, now: datetime) -> None:
        EventStateMachine.ensure(self.status, EventStatus.PENDING_REVIEW)
        self.status = EventStatus.PENDING_REVIEW
        self.revision += 1
        self.review_note = None
        self.reviewed_by = None
        self.reviewed_at = None
        self.updated_at = now

    def approve(self, reviewer: UserId, comment: str | None, now: datetime) -> None:
        EventStateMachine.ensure(self.status, EventStatus.PUBLISHED)
        self.status = EventStatus.PUBLISHED
        self.reviewed_by = reviewer
        self.reviewed_at = now
        self.review_note = comment
        self.published_at = now
        self.updated_at = now

    def reject(self, reviewer: UserId, comment: str, now: datetime) -> None:
        if not comment.strip():
            raise ValidationError("审核不通过必须填写理由")
        EventStateMachine.ensure(self.status, EventStatus.REVIEW_REJECTED)
        self.status = EventStatus.REVIEW_REJECTED
        self.reviewed_by = reviewer
        self.reviewed_at = now
        self.review_note = comment.strip()
        self.updated_at = now

    def finish(self, now: datetime) -> None:
        EventStateMachine.ensure(self.status, EventStatus.ENDED)
        self.status = EventStatus.ENDED
        self.updated_at = now

    def cancel(self, now: datetime) -> None:
        EventStateMachine.ensure(self.status, EventStatus.CANCELLED)
        self.status = EventStatus.CANCELLED
        self.updated_at = now

    def withdraw_for_review(self, now: datetime) -> None:
        EventStateMachine.ensure(self.status, EventStatus.PENDING_REVIEW)
        self.status = EventStatus.PENDING_REVIEW
        self.revision += 1
        self.review_note = None
        self.reviewed_by = None
        self.reviewed_at = None
        self.updated_at = now

    def unlist(self, reason: str, by: UserId, now: datetime) -> None:
        if self.status not in (EventStatus.PUBLISHED, EventStatus.ENDED):
            raise IllegalTransition("只有已发布或已结束的活动可以下架")
        self.visibility = Visibility.DELISTED
        self.delisting_reason = reason
        self.updated_at = now

    def relist(self, by: UserId, now: datetime) -> None:
        self.visibility = Visibility.LISTED
        self.delisting_reason = None
        self.updated_at = now

    def apply_edit(self, patch: "EventPatch", now: datetime) -> None:
        if self.status in (EventStatus.ENDED, EventStatus.CANCELLED):
            raise IllegalTransition("已结束或已取消的活动不能编辑")
        for field in (
            "title",
            "description",
            "cover_url",
            "location",
            "start_at",
            "end_at",
            "sale_start_at",
            "registration_deadline",
        ):
            value = getattr(patch, field)
            if value is not None:
                setattr(self, field, value)
        self.updated_at = now

    def sync_derived(self, sessions: Sequence[EventSession]) -> None:
        if not sessions:
            self.start_at = None
            self.end_at = None
            self.min_price = None
            return
        self.start_at = min(session.start_at for session in sessions)
        self.end_at = max(session.end_at for session in sessions)
        prices = [
            ticket.price for session in sessions for ticket in session.ticket_types
        ]
        self.min_price = min(prices) if prices else None

    def assert_cancellable(
        self, now: datetime, earliest_session_start: datetime | None
    ) -> None:
        if self.status not in EventStateMachine.CANCELLABLE:
            raise IllegalTransition("当前状态不能取消活动")
        if self.status is EventStatus.PUBLISHED:
            if earliest_session_start is None:
                raise IllegalTransition("缺少场次信息，不能取消")
            if now >= earliest_session_start:
                raise IllegalTransition("活动已开始，不能取消")

    def assert_registrable(self, now: datetime) -> None:
        if self.status is not EventStatus.PUBLISHED:
            raise ValidationError("活动未发布，不能报名")
        if self.visibility is not Visibility.LISTED:
            raise ValidationError("活动已下架，不能报名")
        if now < self.sale_start_at:
            raise ValidationError("活动尚未开售")
        if now > self.registration_deadline:
            raise ValidationError("报名已截止")

    def is_visible_in_search(self) -> bool:
        return (
            self.status in (EventStatus.PUBLISHED, EventStatus.ENDED)
            and self.visibility is Visibility.LISTED
        )


@dataclass(frozen=True, slots=True)
class EventSnapshot:
    title: str
    description: str
    cover_url: str | None
    location: str
    start_at: datetime | None
    end_at: datetime | None
    sale_start_at: datetime
    registration_deadline: datetime
    session_count: int
    capacities: tuple[int, ...]
    session_locations: tuple[str, ...]
    session_times: tuple[tuple[EventSessionId, datetime, datetime], ...]
    ticket_prices: tuple[Decimal, ...]

    @classmethod
    def from_event(
        cls, event: Event, sessions: Sequence[EventSession]
    ) -> "EventSnapshot":
        return cls(
            title=event.title,
            description=event.description,
            cover_url=event.cover_url,
            location=event.location,
            start_at=event.start_at,
            end_at=event.end_at,
            sale_start_at=event.sale_start_at,
            registration_deadline=event.registration_deadline,
            session_count=len(sessions),
            capacities=tuple(sorted(session.capacity for session in sessions)),
            session_locations=tuple(
                sorted(session.location for session in sessions)
            ),
            session_times=tuple(
                sorted(
                    (session.id, session.start_at, session.end_at)
                    for session in sessions
                )
            ),
            ticket_prices=tuple(
                sorted(
                    ticket.price
                    for session in sessions
                    for ticket in session.ticket_types
                )
            ),
        )


