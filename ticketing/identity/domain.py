"""身份领域实体：用户、会话、组织者申请、黑名单、检票授权。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from ticketing.shared.errors import IllegalTransition, ValidationError
from ticketing.shared.types import (
    ApplicationStatus,
    EventSessionId,
    Role,
    UserId,
)


@dataclass
class User:
    id: UserId
    account: str
    display_name: str
    password_hash: str
    phone: str
    roles: set[Role]
    is_active: bool
    failed_login_count: int
    locked_until: datetime | None
    created_at: datetime
    version: int

    def has_role(self, role: Role) -> bool:
        return role in self.roles

    def grant_role(self, role: Role, now: datetime) -> None:
        if role not in self.roles:
            self.roles.add(role)
            self.version += 1

    def revoke_role(self, role: Role, now: datetime) -> None:
        if role in self.roles:
            self.roles.discard(role)
            self.version += 1


@dataclass
class AuthSession:
    token_hash: str
    user_id: UserId
    issued_at: datetime
    last_active_at: datetime

    def is_expired(
        self, now: datetime, idle: timedelta = timedelta(minutes=30)
    ) -> bool:
        return now - self.last_active_at > idle


@dataclass
class OrganizerApplication:
    id: str
    applicant_id: UserId
    reason: str
    status: ApplicationStatus
    submitted_at: datetime
    reviewed_by: UserId | None = None
    review_note: str | None = None
    reviewed_at: datetime | None = None

    def approve(self, admin: UserId, now: datetime) -> None:
        self._ensure_pending()
        self.status = ApplicationStatus.APPROVED
        self.reviewed_by = admin
        self.reviewed_at = now

    def reject(self, admin: UserId, note: str, now: datetime) -> None:
        self._ensure_pending()
        if not note.strip():
            raise ValidationError("退回申请必须填写理由")
        self.status = ApplicationStatus.REJECTED
        self.reviewed_by = admin
        self.review_note = note
        self.reviewed_at = now

    def _ensure_pending(self) -> None:
        if self.status is not ApplicationStatus.SUBMITTED:
            raise IllegalTransition("该申请已处理，不能重复审批")


@dataclass(frozen=True, slots=True)
class BlacklistEntry:
    organizer_id: UserId
    participant_id: UserId
    reason: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class SessionAssignment:
    session_id: EventSessionId
    inspector_id: UserId
    assigned_by: UserId
    assigned_at: datetime
    revoked_at: datetime | None = None

    @property
    def is_active(self) -> bool:
        return self.revoked_at is None
