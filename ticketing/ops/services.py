"""运营任务应用服务：单事件一个事务投递，失败指数退避。"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Callable

from ticketing.shared.dto import DomainEvent, JobReport
from ticketing.shared.ports import BackupService

from .ports import OperationsScope


class OperationsJobService:
    def __init__(
        self,
        *,
        scope_factory: Callable[[], OperationsScope],
        backup_service: BackupService,
    ) -> None:
        self._scope_factory = scope_factory
        self._backup = backup_service

    def relay_outbox(self, now: datetime, limit: int = 100) -> JobReport:
        with self._scope_factory() as scope:
            pending = list(scope.outbox.fetch_pending(limit, now))

        success = 0
        failed = 0
        details: list[str] = []
        for message in pending:
            try:
                with self._scope_factory() as scope:
                    scope.notification.handle_event(
                        DomainEvent(
                            event_type=message.event_type,
                            occurred_at=now,
                            payload=message.payload,
                        ),
                        now,
                    )
                    scope.outbox.mark_published(message.id, now)
                success += 1
            except Exception as exc:
                failed += 1
                details.append(f"{message.id}: {exc}")
                delay = min(2 ** (message.attempts + 1), 300)
                with self._scope_factory() as scope:
                    scope.outbox.mark_failed(
                        message.id, str(exc), now + timedelta(seconds=delay)
                    )

        return JobReport(success=success, failed=failed, details=tuple(details))

    def backup(self, now: datetime) -> JobReport:
        details: list[str] = []
        for _ in range(2):
            try:
                result = self._backup.backup(now)
                return JobReport(
                    success=1, failed=0, details=(result.path,)
                )
            except Exception as exc:
                details.append(str(exc))
        return JobReport(success=0, failed=1, details=tuple(details))
