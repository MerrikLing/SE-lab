"""审计日志契约。

放在 shared 是因为 AuditPort 被所有业务模块依赖；业务模块不得 import audit 模块。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Mapping

from .context import ActorContext
from .errors import ValidationError
from .types import AuditResult, Role, UserId


@dataclass(frozen=True, slots=True)
class AuditEntry:
    id: str
    at: datetime
    actor_id: UserId | None
    actor_account: str | None
    actor_role: Role | None
    action: str
    target_type: str
    target_id: str
    before: Mapping[str, object] | None = None
    after: Mapping[str, object] | None = None
    result: AuditResult = AuditResult.SUCCESS
    ip: str | None = None

    def __post_init__(self) -> None:
        if self.actor_id is None and not self.actor_account:
            raise ValidationError("审计日志必须有操作人或操作账号")


_ROLE_PRIORITY = (Role.ADMIN, Role.ORGANIZER, Role.INSPECTOR, Role.PARTICIPANT)


def new_audit_entry(
    *,
    action: str,
    actor: ActorContext | None,
    target_type: str,
    target_id: str,
    now: datetime,
    before: Mapping[str, object] | None = None,
    after: Mapping[str, object] | None = None,
    ip: str | None = None,
    actor_account: str | None = None,
    result: AuditResult = AuditResult.SUCCESS,
) -> AuditEntry:
    role: Role | None = None
    if actor is not None:
        role = next((item for item in _ROLE_PRIORITY if item in actor.roles), None)
    return AuditEntry(
        id=uuid.uuid4().hex,
        at=now,
        actor_id=actor.user_id if actor else None,
        actor_account=actor_account,
        actor_role=role,
        action=action,
        target_type=target_type,
        target_id=target_id,
        before=before,
        after=after,
        result=result,
        ip=ip or (actor.ip if actor else None),
    )
