"""调用者上下文与权限判定所需的扁平事实。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .types import EventSessionId, RegistrationId, Role, UserId


@dataclass(frozen=True, slots=True)
class ActorContext:
    user_id: UserId
    roles: frozenset[Role]
    auth_session_id: str | None = None
    ip: str | None = None

    def has_role(self, role: Role) -> bool:
        return role in self.roles


SYSTEM_ACTOR = ActorContext(user_id=UserId("system"), roles=frozenset({Role.ADMIN}))


@dataclass(frozen=True, slots=True)
class AccessContext:
    """只放扁平事实，不引用任何业务实体；规则对象不查库。"""

    actor: ActorContext
    owner_id: UserId | None = None
    participant_id: UserId | None = None
    purchaser_id: UserId | None = None
    session_id: EventSessionId | None = None
    registration_id: RegistrationId | None = None
    is_blacklisted: bool = False
    inspector_assigned: bool = False
    has_checked_in: bool = False
    is_event_visible: bool = True
    now: datetime | None = None
