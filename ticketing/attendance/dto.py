from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from ticketing.shared.types import CheckInMethod, RegistrationId


class CheckInOutcome(StrEnum):
    CHECKED_IN = "checked_in"
    ALREADY_CHECKED_IN = "already_checked_in"


@dataclass(frozen=True, slots=True)
class CheckInResult:
    outcome: CheckInOutcome
    registration_id: RegistrationId
    checked_in_at: datetime | None = None
    method: CheckInMethod | None = None
