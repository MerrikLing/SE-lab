"""跨层传输对象：分页、席位、视图、事件与任务报告。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Generic, Mapping, Sequence, TypeVar

from .types import (
    EventId,
    EventSessionId,
    EventStatus,
    IdempotencyStatus,
    RegistrationId,
    RegistrationStatus,
    SeatClaimReason,
    TicketTypeId,
    UserId,
)

T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class PageRequest:
    page: int = 1
    size: int = 20


@dataclass(frozen=True, slots=True)
class Page(Generic[T]):
    items: Sequence[T]
    total: int
    page: int
    size: int


@dataclass(frozen=True, slots=True)
class SeatClaim:
    granted: bool
    reason: SeatClaimReason
    ticket_type_id: TicketTypeId
    seat_no: int | None = None
    waitlist_no: int | None = None


@dataclass(frozen=True, slots=True)
class SeatSnapshot:
    session_id: EventSessionId
    capacity: int
    booked: int
    waitlist_count: int
    ticket_sold: Mapping[TicketTypeId, int]


@dataclass(frozen=True, slots=True)
class TicketToken:
    registration_id: RegistrationId
    session_id: EventSessionId
    nonce: str
    issued_at: datetime


@dataclass(frozen=True, slots=True)
class InvalidationReport:
    invalidated: int
    refunded: int
    skipped_terminal: int


@dataclass(frozen=True, slots=True)
class JobReport:
    success: int
    failed: int
    details: Sequence[str] = ()


@dataclass(frozen=True, slots=True)
class SortSpec:
    field: str
    descending: bool = False


@dataclass(frozen=True, slots=True)
class EventSearchCriteria:
    location: str | None = None
    start_from: datetime | None = None
    start_to: datetime | None = None
    organizer: str | None = None
    min_price: Decimal | None = None
    max_price: Decimal | None = None
    keyword: str | None = None
    sorts: Sequence[SortSpec] = ()
    page: PageRequest = field(default_factory=PageRequest)


@dataclass(frozen=True, slots=True)
class EventCardView:
    event_id: EventId
    title: str
    location: str
    start_at: datetime
    min_price: Decimal
    remaining: int
    organizer_name: str


@dataclass(frozen=True, slots=True)
class PendingEventView:
    event_id: EventId
    title: str
    organizer_name: str
    submitted_at: datetime
    revision: int
    location: str
    start_at: datetime | None
    end_at: datetime | None
    min_price: Decimal | None
    status: EventStatus
    session_count: int


@dataclass(frozen=True, slots=True)
class TicketTypeView:
    ticket_type_id: TicketTypeId
    name: str
    price: Decimal
    quota: int
    sold: int
    remaining: int


@dataclass(frozen=True, slots=True)
class SessionDetailView:
    session_id: EventSessionId
    start_at: datetime
    end_at: datetime
    location: str
    capacity: int
    booked: int
    remaining: int
    ticket_types: Sequence[TicketTypeView]


@dataclass(frozen=True, slots=True)
class EventDetailView:
    event_id: EventId
    title: str
    category: str
    location: str
    description: str
    cover_url: str | None
    start_at: datetime | None
    end_at: datetime | None
    sale_start_at: datetime
    registration_deadline: datetime
    organizer_name: str
    average_rating: Decimal
    sessions: Sequence[SessionDetailView]


@dataclass(frozen=True, slots=True)
class RosterRow:
    registration_id: RegistrationId
    participant_name: str
    phone: str
    status: RegistrationStatus
    ticket_type: str
    session_id: EventSessionId
    waitlist_no: int | None
    checked_in_at: datetime | None


@dataclass(frozen=True, slots=True)
class SessionStats:
    session_id: EventSessionId
    capacity: int
    booked: int
    remaining: int
    waitlisted: int
    checked_in: int
    absent: int
    participation_rate: Decimal


@dataclass(frozen=True, slots=True)
class EventStats:
    event_id: EventId
    sessions: Sequence[SessionStats]
    total_capacity: int
    total_booked: int
    total_remaining: int
    total_waitlisted: int
    total_checked_in: int
    total_absent: int
    participation_rate: Decimal


@dataclass(frozen=True, slots=True)
class PlatformStats:
    from_at: datetime
    to_at: datetime
    activities: int
    registrations: int
    checked_in: int
    participation_rate: Decimal


@dataclass(frozen=True, slots=True)
class ExportedFile:
    filename: str
    content: bytes
    content_type: str


@dataclass(frozen=True, slots=True)
class AuditFilter:
    from_at: datetime | None = None
    to_at: datetime | None = None
    actor_id: UserId | None = None
    target_type: str | None = None
    target_id: str | None = None
    page: PageRequest = field(default_factory=PageRequest)


@dataclass(frozen=True, slots=True)
class IdempotencyRecord:
    actor_id: UserId
    scope: str
    key: str
    request_hash: str
    status: IdempotencyStatus
    result_json: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class SaleWindow:
    event_id: EventId
    sale_start_at: datetime
    event_title: str = ""


@dataclass(frozen=True, slots=True)
class DomainEvent:
    event_type: str
    occurred_at: datetime
    payload: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class OutboxMessage:
    id: str
    event_type: str
    payload: Mapping[str, str]
    created_at: datetime
    published_at: datetime | None
    attempts: int
    last_error: str | None
    next_attempt_at: datetime | None


@dataclass(frozen=True, slots=True)
class BackupResult:
    created_at: datetime
    path: str
    size_bytes: int
