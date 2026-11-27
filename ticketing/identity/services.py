"""身份应用服务：注册、登录、会话、组织者申请。"""

from __future__ import annotations

import uuid
from datetime import datetime

from ticketing.shared.audit import new_audit_entry
from ticketing.shared.context import AccessContext, ActorContext
from ticketing.shared.dto import Page, PageRequest
from ticketing.shared.errors import (
    AccountLocked,
    AuthenticationError,
    ConflictError,
    NotFoundError,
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

from .domain import BlacklistEntry, OrganizerApplication, User
from .dto import LoginCommand, LoginResult, RegisterUserCommand, UserSummary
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

    def authenticate(
        self, token: str, now: datetime, ip: str | None = None
    ) -> ActorContext | None:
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
            ip=ip,
        )

    def logout(self, token: str) -> None:
        self._tokens.revoke(token)

    def find_user_id(self, account: str) -> UserId | None:
        text = account.strip()
        user = self._users.find_user_by_account(text) or self._users.get_user(
            UserId(text)
        )
        return user.id if user else None

    def profile(self, actor: ActorContext) -> UserSummary:
        user = self._users.get_user(actor.user_id)
        if user is None:
            raise NotFoundError("用户不存在")
        return UserSummary.from_user(user)

    def user_summary(self, user_id: UserId) -> UserSummary | None:
        user = self._users.get_user(user_id)
        return UserSummary.from_user(user) if user else None

    def list_inspectors(self, actor: ActorContext) -> list[UserSummary]:
        if not actor.has_role(Role.ORGANIZER):
            raise PermissionDenied("只有组织者可以查看检票员列表")
        return [
            UserSummary.from_user(user)
            for user in self._users.list_by_role(Role.INSPECTOR)
        ]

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


class AccountAdminService:
    def __init__(
        self,
        *,
        users: UserRepository,
        access: AccessRepository,
        audit: AuditPort,
        access_policy: AccessPolicy | None = None,
    ) -> None:
        self._users = users
        self._access = access
        self._audit = audit
        self._access_policy = access_policy or AccessPolicy(default_access_rules())

    def list_pending_applications(
        self, actor: ActorContext, page: PageRequest
    ) -> Page[OrganizerApplication]:
        self._access_policy.require(AccessContext(actor=actor), Action.ORG_APPROVE)
        return self._access.list_pending_applications(page)

    def approve_organizer(
        self,
        app_id: str,
        approve: bool,
        note: str,
        actor: ActorContext,
        now: datetime,
    ) -> OrganizerApplication:
        self._access_policy.require(AccessContext(actor=actor), Action.ORG_APPROVE)
        application = self._access.get_application(app_id)
        if application is None:
            raise NotFoundError("组织者申请不存在")

        before = {"status": application.status.value}
        if approve:
            application.approve(actor.user_id, now)
        else:
            application.reject(actor.user_id, note, now)
        self._access.save_application(application)

        if approve:
            user = self._users.get_user(application.applicant_id)
            if user is None:
                raise NotFoundError("申请人不存在")
            user.grant_role(Role.ORGANIZER, now)
            self._users.save_user(user)

        self._audit.record_success(
            new_audit_entry(
                action="organizer:approve" if approve else "organizer:reject",
                actor=actor,
                target_type="organizer_application",
                target_id=application.id,
                before=before,
                after={"status": application.status.value},
                now=now,
            )
        )
        return application

    def change_role(
        self,
        user_id: UserId,
        role: Role,
        grant: bool,
        actor: ActorContext,
        now: datetime,
    ) -> User:
        self._access_policy.require(AccessContext(actor=actor), Action.ROLE_MANAGE)
        user = self._users.get_user(user_id)
        if user is None:
            raise NotFoundError("用户不存在")

        before = {"roles": sorted(item.value for item in user.roles)}
        if grant:
            user.grant_role(role, now)
        else:
            user.revoke_role(role, now)
        self._users.save_user(user)

        self._audit.record_success(
            new_audit_entry(
                action="user:role",
                actor=actor,
                target_type="user",
                target_id=str(user.id),
                before=before,
                after={"roles": sorted(item.value for item in user.roles)},
                now=now,
            )
        )
        return user

    def blacklist(
        self, participant_id: UserId, reason: str, actor: ActorContext, now: datetime
    ) -> None:
        self._access_policy.require(
            AccessContext(
                actor=actor, owner_id=actor.user_id, participant_id=participant_id
            ),
            Action.BLACKLIST,
        )
        if not reason.strip():
            raise ValidationError("拉黑必须填写理由")
        self._access.add_blacklist(
            BlacklistEntry(
                organizer_id=actor.user_id,
                participant_id=participant_id,
                reason=reason.strip(),
                created_at=now,
            )
        )
        self._audit.record_success(
            new_audit_entry(
                action="blacklist:add",
                actor=actor,
                target_type="user",
                target_id=str(participant_id),
                after={"reason": reason.strip()},
                now=now,
            )
        )

    def unblacklist(
        self, participant_id: UserId, actor: ActorContext, now: datetime
    ) -> None:
        self._access_policy.require(
            AccessContext(
                actor=actor, owner_id=actor.user_id, participant_id=participant_id
            ),
            Action.BLACKLIST,
        )
        self._access.remove_blacklist(actor.user_id, participant_id)
        self._audit.record_success(
            new_audit_entry(
                action="blacklist:remove",
                actor=actor,
                target_type="user",
                target_id=str(participant_id),
                now=now,
            )
        )
