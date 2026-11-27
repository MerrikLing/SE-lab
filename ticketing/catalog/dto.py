"""活动创作与查询用例的输入。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from ticketing.shared.types import EventId, EventStatus, Visibility

from .domain import Event


@dataclass(frozen=True, slots=True)
class OwnedEventView:
    event_id: EventId
    title: str
    category: str
    location: str
    status: EventStatus
    visibility: Visibility
    start_at: datetime | None
    end_at: datetime | None
    sale_start_at: datetime
    registration_deadline: datetime
    min_price: Decimal | None
    revision: int
    session_count: int


@dataclass(frozen=True, slots=True)
class TicketTypeDraft:
    name: str
    price: Decimal
    quota: int


@dataclass(frozen=True, slots=True)
class SessionDraft:
    start_at: datetime
    end_at: datetime
    location: str
    capacity: int
    ticket_types: tuple[TicketTypeDraft, ...]


@dataclass(frozen=True, slots=True)
class CreateEventCommand:
    title: str
    category: str
    location: str
    description: str
    cover_url: str | None
    sale_start_at: datetime
    registration_deadline: datetime
    sessions: tuple[SessionDraft, ...]
    now: datetime


@dataclass(frozen=True, slots=True)
class UpdateSessionCommand:
    start_at: datetime | None = None
    end_at: datetime | None = None
    location: str | None = None
    capacity: int | None = None


@dataclass(frozen=True, slots=True)
class UpdateTicketTypeCommand:
    name: str | None = None
    price: Decimal | None = None
    quota: int | None = None


@dataclass(frozen=True, slots=True)
class CancelEventResult:
    event: Event
    invalidated: int
    refunded: int
    skipped_terminal: int
