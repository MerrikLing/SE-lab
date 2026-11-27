from __future__ import annotations

from datetime import datetime
from typing import Protocol

from ticketing.shared.types import NotificationType, UserId

from .domain import NotificationMessage


class NotificationRepository(Protocol):
    def add_message(self, message: NotificationMessage) -> None: ...
    def list_messages(self, user_id: UserId) -> list[NotificationMessage]: ...
    def mark_read(
        self, message_id: str, user_id: UserId, now: datetime
    ) -> bool: ...
    def exists_dedupe(
        self, user_id: UserId, type_: NotificationType, dedupe_key: str
    ) -> bool: ...
