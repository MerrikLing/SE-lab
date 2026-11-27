"""站内消息。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Mapping

from ticketing.shared.types import EventId, NotificationType, UserId


@dataclass
class NotificationMessage:
    id: str
    user_id: UserId
    type: NotificationType
    event_id: EventId | None
    payload: Mapping[str, str]
    created_at: datetime
    read_at: datetime | None
    dedupe_key: str

    def mark_read(self, now: datetime) -> None:
        if self.read_at is None:
            self.read_at = now
