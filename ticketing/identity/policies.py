"""身份域规则对象：密码、登录节流、权限规则表。"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Callable, ClassVar, Mapping

from ticketing.shared.context import AccessContext, ActorContext
from ticketing.shared.errors import PermissionDenied, ValidationError
from ticketing.shared.types import Action, Role

Rule = Callable[[AccessContext], bool]


class PasswordPolicy:
    MIN_LENGTH: ClassVar[int] = 8

    def validate(self, raw: str) -> None:
        if len(raw) < self.MIN_LENGTH:
            raise ValidationError(f"密码至少 {self.MIN_LENGTH} 位")
        if not any(char.isalpha() for char in raw):
            raise ValidationError("密码必须包含字母")
        if not any(char.isdigit() for char in raw):
            raise ValidationError("密码必须包含数字")


class LoginThrottlePolicy:
    MAX_FAILURES: ClassVar[int] = 5
    LOCK_DURATION: ClassVar[timedelta] = timedelta(minutes=15)

    def is_locked(self, locked_until: datetime | None, now: datetime) -> bool:
        return locked_until is not None and now < locked_until

    def next_state(
        self,
        failures: int,
        locked_until: datetime | None,
        success: bool,
        now: datetime,
    ) -> tuple[int, datetime | None]:
        if success:
            return 0, None
        failures += 1
        if failures >= self.MAX_FAILURES:
            return 0, now + self.LOCK_DURATION
        return failures, None


class AccessPolicy:
    """纯函数规则表：只读 AccessContext 的扁平事实，不查库。"""

    def __init__(self, rules: Mapping[Action, Rule]) -> None:
        self._rules = dict(rules)

    def can(self, ctx: AccessContext, action: Action) -> bool:
        rule = self._rules.get(action)
        return bool(rule and rule(ctx))

    def require(self, ctx: AccessContext, action: Action) -> None:
        if not self.can(ctx, action):
            raise PermissionDenied(f"无权执行操作：{action.value}")

    def actions_for(self, actor: ActorContext) -> frozenset[Action]:
        """返回该角色在资源事实最有利时可见的入口，用于界面导航。"""
        neutral = AccessContext(
            actor=actor,
            owner_id=actor.user_id,
            participant_id=actor.user_id,
            purchaser_id=actor.user_id,
            inspector_assigned=True,
            has_checked_in=True,
        )
        return frozenset(
            action for action, rule in self._rules.items() if rule(neutral)
        )


def _has_role(role: Role) -> Rule:
    return lambda ctx: ctx.actor.has_role(role)


def _organizer_owner(ctx: AccessContext) -> bool:
    return (
        ctx.actor.has_role(Role.ORGANIZER) and ctx.owner_id == ctx.actor.user_id
    )


def _assigned_inspector(ctx: AccessContext) -> bool:
    return ctx.actor.has_role(Role.INSPECTOR) and ctx.inspector_assigned


def _checked_in_participant(ctx: AccessContext) -> bool:
    return (
        ctx.actor.has_role(Role.PARTICIPANT)
        and ctx.participant_id == ctx.actor.user_id
        and ctx.has_checked_in
    )


def _can_register(ctx: AccessContext) -> bool:
    return (
        ctx.actor.has_role(Role.PARTICIPANT)
        and ctx.is_event_visible
        and not ctx.is_blacklisted
    )


def _can_cancel_registration(ctx: AccessContext) -> bool:
    return ctx.actor.has_role(Role.PARTICIPANT) and (
        ctx.participant_id == ctx.actor.user_id
        or ctx.purchaser_id == ctx.actor.user_id
    )


def default_access_rules() -> Mapping[Action, Rule]:
    admin = _has_role(Role.ADMIN)
    participant = _has_role(Role.PARTICIPANT)
    return {
        Action.EVENT_CREATE: _has_role(Role.ORGANIZER),
        Action.EVENT_EDIT: _organizer_owner,
        Action.EVENT_SUBMIT: _organizer_owner,
        Action.EVENT_CANCEL: _organizer_owner,
        Action.EVENT_REVIEW: admin,
        Action.EVENT_UNLIST: admin,
        Action.REGISTER: _can_register,
        Action.REGISTRATION_CANCEL: _can_cancel_registration,
        Action.CHECKIN_SCAN: _assigned_inspector,
        Action.CHECKIN_MAKEUP: _assigned_inspector,
        Action.ROSTER_VIEW: lambda ctx: (
            _organizer_owner(ctx) or _assigned_inspector(ctx)
        ),
        Action.ROSTER_EXPORT: _organizer_owner,
        Action.FULL_EXPORT_REQUEST: _organizer_owner,
        Action.FULL_EXPORT_APPROVE: admin,
        Action.EVALUATE: _checked_in_participant,
        Action.REPORT: participant,
        Action.REPORT_HANDLE: admin,
        Action.BLACKLIST: _organizer_owner,
        Action.ASSIGN_INSPECTOR: _organizer_owner,
        Action.ORG_APPLY: participant,
        Action.ORG_APPROVE: admin,
        Action.AUDIT_QUERY: admin,
        Action.STATS_VIEW: lambda ctx: _organizer_owner(ctx) or admin(ctx),
        Action.ROLE_MANAGE: admin,
        Action.MESSAGE_VIEW: lambda ctx: bool(ctx.actor.roles),
    }
