from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from ticketing.shared.ports import OutboxPort

if TYPE_CHECKING:
    from ticketing.notification.services import NotificationService


class OperationsScope(Protocol):
    outbox: OutboxPort
    notification: "NotificationService"

    def __enter__(self) -> "OperationsScope": ...
    def __exit__(self, exc_type, exc, tb) -> bool | None: ...
