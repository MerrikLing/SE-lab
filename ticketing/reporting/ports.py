from __future__ import annotations

from typing import Protocol

from ticketing.shared.dto import Page, PageRequest
from ticketing.shared.types import EventId, UserId

from .domain import ExportRequest


class ExportRequestRepository(Protocol):
    def get(self, request_id: str) -> ExportRequest | None: ...
    def add(self, request: ExportRequest) -> None: ...
    def save(self, request: ExportRequest) -> None: ...
    def find_approved(
        self, event_id: EventId, requester_id: UserId
    ) -> ExportRequest | None: ...
    def list_pending(self, page: PageRequest) -> Page[ExportRequest]: ...
