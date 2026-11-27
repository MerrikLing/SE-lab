from __future__ import annotations

from datetime import datetime
from typing import Collection, Protocol, Sequence

from ticketing.shared.types import (
    EventId,
    EventSessionId,
    EventStatus,
    RegistrationId,
    RegistrationStatus,
    TicketTypeId,
    UserId,
    Visibility,
)

from .domain import Registration


class EventBooking(Protocol):
    id: EventId
    organizer_id: UserId
    title: str
    status: EventStatus
    visibility: Visibility
    sale_start_at: datetime
    registration_deadline: datetime

    def assert_registrable(self, now: datetime) -> None: ...


class TicketBooking(Protocol):
    id: TicketTypeId
    name: str
    quota: int
    sold_count: int


class SessionBooking(Protocol):
    id: EventSessionId
    event_id: EventId
    start_at: datetime
    settled_at: datetime | None

    def assert_accepting(self, now: datetime) -> None: ...

    def find_ticket_type(
        self, ticket_type_id: TicketTypeId
    ) -> TicketBooking | None: ...


class RegistrationRepository(Protocol):
    def get(self, registration_id: RegistrationId) -> Registration | None: ...
    def get_for_update(
        self, registration_id: RegistrationId
    ) -> Registration | None: ...
    def add(self, registration: Registration) -> None: ...
    def save(self, registration: Registration) -> None: ...
    def find_active(
        self, session_id: EventSessionId, participant_id: UserId
    ) -> Registration | None: ...
    def list_by_session(
        self,
        session_id: EventSessionId,
        statuses: Collection[RegistrationStatus] | None = None,
    ) -> Sequence[Registration]: ...
    def list_by_event(
        self,
        event_id: EventId,
        statuses: Collection[RegistrationStatus] | None = None,
    ) -> Sequence[Registration]: ...
    def list_by_participant(
        self, participant_id: UserId
    ) -> Sequence[Registration]: ...
    def list_by_purchaser(
        self, purchaser_id: UserId
    ) -> Sequence[Registration]: ...
    def next_waitlist_candidates(
        self,
        session_id: EventSessionId,
        after_waitlist_no: int | None = None,
        limit: int = 50,
    ) -> Sequence[Registration]: ...
    def count_active(self, session_id: EventSessionId) -> int: ...
    def exists_checked_in(
        self, session_id: EventSessionId, participant_id: UserId
    ) -> bool: ...
