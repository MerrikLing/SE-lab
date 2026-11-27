"""评价、举报、收藏。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ticketing.shared.errors import IllegalTransition, ValidationError
from ticketing.shared.types import EventId, EventSessionId, ReportStatus, UserId


@dataclass(frozen=True, slots=True)
class Evaluation:
    id: str
    event_id: EventId
    session_id: EventSessionId
    participant_id: UserId
    rating: int
    content: str
    created_at: datetime

    def __post_init__(self) -> None:
        if not 1 <= self.rating <= 5:
            raise ValidationError("评分必须在 1 到 5 之间")


@dataclass
class Report:
    id: str
    event_id: EventId
    reporter_id: UserId
    reason: str
    status: ReportStatus
    handled_by: UserId | None
    result_note: str | None
    created_at: datetime
    handled_at: datetime | None

    def dismiss(self, admin: UserId, note: str, now: datetime) -> None:
        self._decide(ReportStatus.DISMISSED, admin, note, now)

    def warn(self, admin: UserId, note: str, now: datetime) -> None:
        self._decide(ReportStatus.WARNED, admin, note, now)

    def unlist(self, admin: UserId, note: str, now: datetime) -> None:
        self._decide(ReportStatus.UNLISTED, admin, note, now)

    def _decide(
        self, status: ReportStatus, admin: UserId, note: str, now: datetime
    ) -> None:
        if self.status is not ReportStatus.PENDING:
            raise IllegalTransition("该举报已处理")
        if not note.strip():
            raise ValidationError("处理举报必须填写结论")
        self.status = status
        self.handled_by = admin
        self.result_note = note.strip()
        self.handled_at = now


@dataclass(frozen=True, slots=True)
class Favorite:
    user_id: UserId
    event_id: EventId
    created_at: datetime
