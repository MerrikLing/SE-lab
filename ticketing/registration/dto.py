"""报名用例的输入输出与幂等结果序列化。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from ticketing.shared.types import (
    CancelOutcome,
    EventId,
    EventSessionId,
    PaymentStatus,
    RegistrationId,
    RegistrationStatus,
    TicketTypeId,
    UserId,
)


class RegistrationOutcomeStatus(StrEnum):
    REGISTERED = "registered"
    WAITLISTED = "waitlisted"
    ALREADY_REGISTERED = "already_registered"
    SESSION_CLOSED = "session_closed"


@dataclass(frozen=True, slots=True)
class RegistrationOutcome:
    participant_id: UserId
    status: RegistrationOutcomeStatus
    registration_id: RegistrationId | None = None
    seat_no: int | None = None
    waitlist_no: int | None = None
    reason: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "participant_id": str(self.participant_id),
            "status": self.status.value,
            "registration_id": str(self.registration_id)
            if self.registration_id
            else None,
            "seat_no": self.seat_no,
            "waitlist_no": self.waitlist_no,
            "reason": self.reason,
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> "RegistrationOutcome":
        registration_id = data.get("registration_id")
        return cls(
            participant_id=UserId(str(data["participant_id"])),
            status=RegistrationOutcomeStatus(str(data["status"])),
            registration_id=RegistrationId(str(registration_id))
            if registration_id
            else None,
            seat_no=data.get("seat_no"),  # type: ignore[arg-type]
            waitlist_no=data.get("waitlist_no"),  # type: ignore[arg-type]
            reason=data.get("reason"),  # type: ignore[arg-type]
        )


@dataclass(frozen=True, slots=True)
class RegisterResult:
    replayed: bool
    outcomes: tuple[RegistrationOutcome, ...]

    def to_json(self) -> str:
        return json.dumps(
            [outcome.to_dict() for outcome in self.outcomes],
            ensure_ascii=False,
            sort_keys=True,
        )

    @classmethod
    def from_json(cls, text: str, replayed: bool = True) -> "RegisterResult":
        return cls(
            replayed=replayed,
            outcomes=tuple(
                RegistrationOutcome.from_dict(item) for item in json.loads(text)
            ),
        )


@dataclass(frozen=True, slots=True)
class RegisterCommand:
    event_id: EventId
    session_id: EventSessionId
    ticket_type_id: TicketTypeId
    beneficiaries: tuple[UserId, ...]
    request_id: str
    now: datetime


@dataclass(frozen=True, slots=True)
class CancelResult:
    outcome: CancelOutcome
    promoted_registration_id: RegistrationId | None = None
    promoted_seat_no: int | None = None


@dataclass(frozen=True, slots=True)
class RegistrationView:
    registration_id: RegistrationId
    event_id: EventId
    event_title: str
    session_id: EventSessionId
    session_start_at: datetime | None
    session_location: str
    ticket_type: str
    status: RegistrationStatus
    waitlist_no: int | None
    seat_no: int | None
    payment_status: PaymentStatus
    created_at: datetime
    checked_in_at: datetime | None
