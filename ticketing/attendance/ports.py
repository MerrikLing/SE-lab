from __future__ import annotations

from typing import Protocol

from ticketing.catalog.ports import EventRepository, EventSessionRepository
from ticketing.registration.ports import RegistrationRepository
from ticketing.shared.ports import AuditPort


class AttendanceScope(Protocol):
    registrations: RegistrationRepository
    sessions: EventSessionRepository
    events: EventRepository
    audit: AuditPort

    def __enter__(self) -> "AttendanceScope": ...
    def __exit__(self, exc_type, exc, tb) -> bool | None: ...
