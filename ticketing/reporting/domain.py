"""完整名单导出申请。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ticketing.shared.errors import IllegalTransition
from ticketing.shared.types import EventId, ExportScope, ExportStatus, UserId


@dataclass
class ExportRequest:
    id: str
    event_id: EventId
    requester_id: UserId
    purpose: str
    scope: ExportScope
    status: ExportStatus
    approved_by: UserId | None
    created_at: datetime
    decided_at: datetime | None

    def approve(self, admin: UserId, now: datetime) -> None:
        self._ensure_pending()
        self.status = ExportStatus.APPROVED
        self.approved_by = admin
        self.decided_at = now

    def reject(self, admin: UserId, now: datetime) -> None:
        self._ensure_pending()
        self.status = ExportStatus.REJECTED
        self.approved_by = admin
        self.decided_at = now

    def _ensure_pending(self) -> None:
        if self.status is not ExportStatus.PENDING:
            raise IllegalTransition("该导出申请已处理")
