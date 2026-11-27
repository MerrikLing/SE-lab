"""身份应用服务：注册、登录、会话、组织者申请。"""

from __future__ import annotations

import uuid
from datetime import datetime

from ticketing.shared.audit import new_audit_entry
from ticketing.shared.context import AccessContext, ActorContext
from ticketing.shared.errors import (
    AccountLocked,
    AuthenticationError,
    ConflictError,
    PermissionDenied,
    ValidationError,
)
from ticketing.shared.ports import AuditPort, PasswordHasher
from ticketing.shared.types import (
    Action,
    ApplicationStatus,
    AuditResult,
    Role,
    UserId,
)

from .domain import OrganizerApplication, User
from .dto import LoginCommand, LoginResult, RegisterUserCommand
from .policies import (
    AccessPolicy,
    LoginThrottlePolicy,
    PasswordPolicy,
    default_access_rules,
)
from .ports import AccessRepository, AuthTokenService, UserRepository


class AuthService:
    def __init__(
        self,
        *,
        users: UserRepository,
        access: AccessRepository,
        hasher: PasswordHasher,
        tokens: AuthTokenService,
        audit: AuditPort,
        password_policy: PasswordPolicy | None = None,
        throttle: LoginThrottlePolicy | None = None,
        access_policy: AccessPolicy | None = None,
    ) -> None:
        self._users = users
        self._access = access
        self._hasher = hasher
        self._tokens = tokens
        self._audit = audit
        self._password_policy = password_policy or PasswordPolicy()
        self._throttle = throttle or LoginThrottlePolicy()
        self._access_policy = access_policy or AccessPolicy(default_access_rules())

    def register(self, cmd: RegisterUserCommand) -> User:
        account = cmd.account.strip()
        if not account:
            raise ValidationError("账号不能为空")
        self._password_policy.validate(cmd.password)
        if self._users.find_user_by_account(account) is not None:
            raise ConflictError("账号已存在")

        user = User(
            id=UserId(uuid.uuid4().hex),
            account=account,
            display_name=cmd.display_name.strip() or account,
            password_hash=self._hasher.hash(cmd.password),
            phone=cmd.phone.strip(),
            roles={Role.PARTICIPANT},
            is_active=True,
            failed_login_count=0,
            locked_until=None,
            created_at=cmd.now,
            version=0,
        )
        self._users.add_user(user)
        self._audit.record_success(
            new_audit_entry(
                action="auth:register",
                actor=None,
                actor_account=account,
                target_type="user",
                target_id=str(user.id),
                now=cmd.now,
            )
        )
        return user

    def login(self, cmd: LoginCommand) -> LoginResult:
        user = self._users.find_user_by_account(cmd.account.strip())
        if user is None or not user.is_active:
            self._audit_failure(cmd, None)
            raise AuthenticationError("账号或密码错误")

        if self._throttle.is_locked(user.locked_until, cmd.now):
            self._audit_failure(cmd, user)
            raise AccountLocked("账号已锁定，请 15 分钟后再试")

        if not self._hasher.verify(cmd.password, user.password_hash):
            user.failed_login_count, user.locked_until = self._throttle.next_state(
                user.failed_login_count, user.locked_until, success=False, now=cmd.now
            )
            self._users.save_user(user)
            self._audit_failure(cmd, user)
            raise AuthenticationError("账号或密码错误")

        if user.failed_login_count or user.locked_until:
            user.failed_login_count, user.locked_until = self._throttle.next_state(
                user.failed_login_count, user.locked_until, success=True, now=cmd.now
            )
            self._users.save_user(user)

        token, session = self._tokens.issue(user.id, cmd.now)
        self._users.save_auth_session(session)
        actor = ActorContext(
            user_id=user.id,
            roles=frozenset(user.roles),
            auth_session_id=session.token_hash,
            ip=cmd.ip,
        )
        self._audit.record_success(
            new_audit_entry(
                action="auth:login",
                actor=actor,
                target_type="user",
                target_id=str(user.id),
                now=cmd.now,
            )
        )
        return LoginResult(user=user, actor=actor, token=token)

    def authenticate(self, token: str, now: datetime) -> ActorContext | None:
        session = self._tokens.resolve(token, now)
        if session is None or session.is_expired(now):
            if session is not None:
                self._tokens.revoke(token)
            return None
        user = self._users.get_user(session.user_id)
        if user is None or not user.is_active:
            self._tokens.revoke(token)
            return None
        self._tokens.touch(token, now)
        return ActorContext(
            user_id=user.id,
            roles=frozenset(user.roles),
            auth_session_id=session.token_hash,
        )

    def logout(self, token: str) -> None:
        self._tokens.revoke(token)

    def apply_organizer(
        self, actor: ActorContext, reason: str, now: datetime
    ) -> OrganizerApplication:
        ctx = AccessContext(actor=actor, participant_id=actor.user_id)
        if not self._access_policy.can(ctx, Action.ORG_APPLY):
            raise PermissionDenied("只有参与者可以申请成为组织者")
        if not reason.strip():
            raise ValidationError("申请理由不能为空")

        application = OrganizerApplication(
            id=uuid.uuid4().hex,
            applicant_id=actor.user_id,
            reason=reason.strip(),
            status=ApplicationStatus.SUBMITTED,
            submitted_at=now,
        )
        self._access.add_application(application)
        self._audit.record_success(
            new_audit_entry(
                action="organizer:apply",
                actor=actor,
                target_type="organizer_application",
                target_id=application.id,
                now=now,
            )
        )
        return application

    def _audit_failure(self, cmd: LoginCommand, user: User | None) -> None:
        self._audit.record_failure(
            new_audit_entry(
                action="auth:login",
                actor=None,
                actor_account=cmd.account.strip(),
                target_type="user",
                target_id=str(user.id) if user else cmd.account.strip(),
                now=cmd.now,
                result=AuditResult.FAILURE,
            )
        )
