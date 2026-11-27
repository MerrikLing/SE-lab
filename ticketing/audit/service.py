"""审计应用服务：成功同事务，失败独立写入并重试。"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Callable

from ticketing.shared.audit import AuditEntry
from ticketing.shared.context import ActorContext
from ticketing.shared.dto import AuditFilter, Page
from ticketing.shared.errors import PermissionDenied
from ticketing.shared.types import AuditResult, Role

from .ports import AuditRepository

logger = logging.getLogger(__name__)

FailureWriter = Callable[[AuditEntry], None]


class AuditService:
    def __init__(
        self,
        repository: AuditRepository,
        failure_writer: FailureWriter | None = None,
    ) -> None:
        self._repository = repository
        self._failure_writer = failure_writer

    def record_success(self, entry: AuditEntry) -> None:
        self._repository.append(replace(entry, result=AuditResult.SUCCESS))

    def record_failure(self, entry: AuditEntry) -> None:
        failed = replace(entry, result=AuditResult.FAILURE)
        writer = self._failure_writer or self._repository.append
        for attempt in range(2):
            try:
                writer(failed)
                return
            except Exception:  # 审计失败不能覆盖原始业务错误
                if attempt == 1:
                    logger.error("审计失败，已重试仍无法写入: %s", failed.id)

    def query(self, flt: AuditFilter, actor: ActorContext) -> Page[AuditEntry]:
        if not actor.has_role(Role.ADMIN):
            raise PermissionDenied("仅管理员可查询审计日志")
        return self._repository.search(flt)
