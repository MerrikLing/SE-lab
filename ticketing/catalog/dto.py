"""活动创作与查询用例的输入。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal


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
