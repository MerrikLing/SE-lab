from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from ticketing.shared.dto import SessionStats
from ticketing.shared.types import (
    CheckInMethod,
    EventId,
    EventSessionId,
    RegistrationId,
)


class CheckInOutcome(StrEnum):
    CHECKED_IN = "checked_in"
    ALREADY_CHECKED_IN = "already_checked_in"


@dataclass(frozen=True, slots=True)
class CheckInResult:
    outcome: CheckInOutcome
    registration_id: RegistrationId
    checked_in_at: datetime | None = None
    method: CheckInMethod | None = None


@dataclass(frozen=True, slots=True)
class SessionCardView:
    session_id: EventSessionId
    event_id: EventId
    event_title: str
    start_at: datetime
    end_at: datetime
    location: str
    capacity: int
    booked: int
    remaining: int
    settled_at: datetime | None
    stats: SessionStats | None
