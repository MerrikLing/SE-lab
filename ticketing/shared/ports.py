"""端口协议：领域/应用层只依赖这些接口，适配器在 composition 注入。"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Protocol, Sequence

from .context import ActorContext
from .dto import (
    AuditFilter,
    BackupResult,
    DomainEvent,
    EventCardView,
    EventDetailView,
    EventSearchCriteria,
    ExportedFile,
    IdempotencyRecord,
    InvalidationReport,
    OutboxMessage,
    Page,
    PlatformStats,
    RosterRow,
    SaleWindow,
    SessionStats,
    TicketToken,
)
from .types import EventId, EventSessionId, ExportScope, UserId

if TYPE_CHECKING:
    from ticketing.audit.domain import AuditEntry
    from ticketing.notification.domain import NotificationMessage

    from .dto import EventStats


class UnitOfWork(Protocol):
    def __enter__(self) -> "UnitOfWork": ...
    def __exit__(self, exc_type, exc, tb) -> bool | None: ...
    def commit(self) -> None: ...
    def rollback(self) -> None: ...


class Clock(Protocol):
    def now(self) -> datetime: ...


class PasswordHasher(Protocol):
    def hash(self, raw: str) -> str: ...
    def verify(self, raw: str, hashed: str) -> bool: ...


class QrCodec(Protocol):
    def sign(self, token: TicketToken) -> str: ...
    def verify(self, raw: str, now: datetime) -> TicketToken: ...


class PaymentGateway(Protocol):
    def refund(self, payment_ref: str) -> None: ...
    def is_refunded(self, payment_ref: str) -> bool: ...


class NotificationSender(Protocol):
    def send(self, message: "NotificationMessage") -> None: ...


class RosterExporter(Protocol):
    def render(self, rows: Sequence[RosterRow], fmt: str, scope: ExportScope) -> ExportedFile: ...


class BackupService(Protocol):
    def backup(self, now: datetime) -> BackupResult: ...


class OutboxPort(Protocol):
    def enqueue(self, event: DomainEvent) -> None: ...
    def fetch_pending(self, limit: int, now: datetime) -> Sequence[OutboxMessage]: ...
    def mark_published(self, outbox_id: str, now: datetime) -> None: ...
    def mark_failed(self, outbox_id: str, error: str, next_at: datetime) -> None: ...


class IdempotencyStore(Protocol):
    def get(self, actor_id: UserId, scope: str, key: str) -> IdempotencyRecord | None: ...
    def put(self, record: IdempotencyRecord) -> None: ...
    def mark_completed(
        self, actor_id: UserId, scope: str, key: str, result_json: str, now: datetime
    ) -> None: ...
    def mark_failed(
        self, actor_id: UserId, scope: str, key: str, message: str, now: datetime
    ) -> None: ...


class AuditPort(Protocol):
    def record_success(self, entry: "AuditEntry") -> None: ...
    def record_failure(self, entry: "AuditEntry") -> None: ...


class AuditQueryPort(Protocol):
    def query(self, flt: AuditFilter, actor: ActorContext) -> Page["AuditEntry"]: ...


class OperationsReadPort(Protocol):
    def sessions_to_settle(self, now: datetime) -> Sequence[EventSessionId]: ...
    def events_to_close(self, now: datetime) -> Sequence[EventId]: ...
    def events_entering_sale(self, now: datetime, until: datetime) -> Sequence[SaleWindow]: ...
    def favorited_user_ids(self, event_id: EventId) -> Sequence[UserId]: ...
    def event_affected_user_ids(self, event_id: EventId) -> Sequence[UserId]: ...
    def assigned_sessions(self, inspector_id: UserId) -> Sequence[EventSessionId]: ...


class EventSearchReadPort(Protocol):
    def search(self, criteria: EventSearchCriteria) -> Page[EventCardView]: ...
    def get_detail(
        self, event_id: EventId, viewer: ActorContext | None
    ) -> EventDetailView | None: ...


class ReportingReadPort(Protocol):
    def roster_rows(self, event_id: EventId) -> Sequence[RosterRow]: ...
    def session_stats(self, session_id: EventSessionId) -> SessionStats | None: ...
    def event_stats(self, event_id: EventId) -> "EventStats": ...
    def platform_stats(self, from_at: datetime, to_at: datetime) -> PlatformStats: ...


class RegistrationInvalidationPort(Protocol):
    def invalidate_for_event(
        self, event_id: EventId, reason: str, now: datetime
    ) -> InvalidationReport: ...
